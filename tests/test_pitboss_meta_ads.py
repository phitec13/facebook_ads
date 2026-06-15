from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from facebook_ads.compliance import ComplianceReviewService
from facebook_ads.config import Settings
from facebook_ads.contracts import CampaignPlanInput, MetaClientConnectionInput
from facebook_ads.meta_ads_service import MetaAdsApiError, MetaAdsConfig, MetaAdsConfigError, MetaAdsService
from facebook_ads.states import MetaAdsDraftStatus, MetaClientConnectionStatus
from facebook_ads.template_service import CampaignTemplateService
from facebook_ads.workflow import DraftPublisher


SAFE_TOKEN_ENCRYPTION_KEY = Fernet.generate_key().decode()


def _settings(**overrides) -> Settings:
    data = {
        "app_env": "production",
        "token_encryption_key": SAFE_TOKEN_ENCRYPTION_KEY,
        "meta_access_token": "test-token",
        "meta_app_id": "test-app",
        "meta_app_secret": "test-secret",
        "meta_business_id": "123456789012345",
        "meta_ad_account_id": "act_123456789012345",
        "meta_page_id": "223456789012345",
        "meta_api_version": "v25.0",
        "meta_dry_run": True,
        "create_ads_as_paused": True,
        "allow_auto_activate": False,
        "require_admin_approval": True,
    }
    data.update(overrides)
    return Settings(**data)


def _config(*, dry_run: bool = True) -> MetaAdsConfig:
    return MetaAdsConfig(
        access_token="test-token",
        app_id="test-app",
        app_secret="test-secret",
        business_id="123456789012345",
        ad_account_id="act_123456789012345",
        page_id="223456789012345",
        api_version="v25.0",
        dry_run=dry_run,
        create_ads_as_paused=True,
        allow_auto_activate=False,
        require_admin_approval=True,
    )


def _plan_input(**overrides) -> CampaignPlanInput:
    data = {
        "client_name": "Thread Labs LLC",
        "casino_location": "Pittsburgh, PA",
        "offer_type": "operator_lead_gen",
        "campaign_objective": "OUTCOME_TRAFFIC",
        "daily_budget_cents": 5000,
        "start_date": date(2026, 7, 1),
        "end_date": date(2026, 7, 15),
        "landing_page_url": "https://example.com/pitboss",
        "messenger_page_destination": "thread-labs-page",
        "compliance_category": "casino_gaming",
        "target_radius_miles": 25,
        "template_key": "b2b_operator_lead_gen",
        "budget_cap_cents": 5000,
        "account_daily_spend_guardrail_cents": 10000,
    }
    data.update(overrides)
    return CampaignPlanInput(**data)


def _connection_input(**overrides) -> MetaClientConnectionInput:
    data = {
        "client_name": "Thread Labs LLC Meta Smoke Test",
        "business_id": "123456789012345",
        "ad_account_id": "act_123456789012345",
        "page_id": "223456789012345",
        "api_version": "v25.0",
        "access_token": "test-client-token",
    }
    data.update(overrides)
    return MetaClientConnectionInput(**data)


def _complete_checklist() -> dict[str, bool]:
    return {field: True for field in ComplianceReviewService.checklist_fields}


def _complete_partner_checklist() -> dict[str, bool]:
    return {field: True for field in DraftPublisher.checklist_fields}


def _ready_publisher_with_draft(*, dry_run: bool = True, meta_service: MetaAdsService | None = None):
    publisher = DraftPublisher(settings=_settings(meta_dry_run=dry_run), meta_ads_service=meta_service)
    connection = publisher.create_connection(_connection_input(), actor="tester")
    connection.connection_status = MetaClientConnectionStatus.READY
    publisher.save_partner_access_checklist(connection.id, _complete_partner_checklist(), actor="tester")
    draft = publisher.generate_draft(_plan_input(), actor="tester", client_connection_id=connection.id)
    publisher.save_draft_checklist(draft.id, _complete_checklist(), actor="tester")
    publisher.submit_for_compliance_review(draft.id, actor="tester")
    publisher.approve(draft.id, actor="tester")
    return publisher, draft


def test_payload_generation_forces_paused_statuses():
    plan = CampaignTemplateService().generate_plan(_plan_input())
    payloads = MetaAdsService(config=_config()).build_payloads(plan)

    assert payloads["campaign"]["status"] == "PAUSED"
    assert payloads["campaign"]["special_ad_categories"] == []
    assert payloads["campaign"]["is_adset_budget_sharing_enabled"] is False
    assert "daily_budget" not in payloads["campaign"]
    assert "lifetime_budget" not in payloads["campaign"]
    assert "bid_amount" not in payloads["campaign"]
    assert payloads["adset"]["status"] == "PAUSED"
    assert {payload["status"] for payload in payloads["creatives"]} == {"PAUSED"}
    assert {payload["status"] for payload in payloads["ads"]} == {"PAUSED"}


def test_live_adcreative_payload_omits_unsupported_status():
    plan = CampaignTemplateService().generate_plan(_plan_input())
    creative_payload = MetaAdsService(config=_config()).build_payloads(plan)["creatives"][0]

    live_payload = MetaAdsService._adcreative_post_payload(creative_payload)

    assert creative_payload["status"] == "PAUSED"
    assert "status" not in live_payload
    assert live_payload["object_story_spec"]["page_id"] == "223456789012345"


@pytest.mark.asyncio
async def test_dry_run_makes_no_write_calls():
    class NoWriteClient:
        async def post(self, *args, **kwargs):
            raise AssertionError("dry-run must not make write calls")

    plan = CampaignTemplateService().generate_plan(_plan_input())
    result = await MetaAdsService(config=_config(dry_run=True), client=NoWriteClient()).dry_run(plan)

    assert result["dry_run"] is True
    assert result["meta_ids"] == {}
    assert result["payloads"]["campaign"]["status"] == "PAUSED"


@pytest.mark.asyncio
async def test_push_is_blocked_when_meta_dry_run_true():
    publisher, draft = _ready_publisher_with_draft(dry_run=True)

    with pytest.raises(MetaAdsConfigError, match="META_DRY_RUN blocks"):
        await publisher.push_to_meta_paused(draft.id, actor="tester")

    assert draft.status == MetaAdsDraftStatus.APPROVED
    assert draft.meta_campaign_id is None
    assert not any(log.action == "pushed_to_meta_paused" for log in draft.audit_logs)


@pytest.mark.asyncio
async def test_campaign_create_failure_stops_before_adset_creative_or_ad_posts():
    class FakeResponse:
        status_code = 400

        def json(self):
            return {
                "error": {
                    "message": "Invalid parameter",
                    "type": "OAuthException",
                    "code": 100,
                    "error_subcode": 4834011,
                    "error_user_title": "Must specify True or False in is_adset_budget_sharing_enabled field",
                    "error_user_msg": "You must specify True or False in the field is_adset_budget_sharing_enabled.",
                    "error_data": {"blame_field_specs": [["is_adset_budget_sharing_enabled"]]},
                    "fbtrace_id": "trace-123",
                }
            }

    class FailingCampaignClient:
        def __init__(self):
            self.calls = []

        async def post(self, url, data):
            self.calls.append((url, data))
            return FakeResponse()

    plan = CampaignTemplateService().generate_plan(_plan_input())
    client = FailingCampaignClient()

    with pytest.raises(MetaAdsApiError) as exc:
        await MetaAdsService(config=_config(dry_run=False), client=client).push_paused(plan)

    assert len(client.calls) == 1
    assert client.calls[0][0].endswith("/act_123456789012345/campaigns")
    assert client.calls[0][1]["status"] == "PAUSED"
    assert client.calls[0][1]["special_ad_categories"] == "[]"
    assert client.calls[0][1]["is_adset_budget_sharing_enabled"] == "false"
    assert not any("/adsets" in url or "/adcreatives" in url or "/ads" in url for url, _ in client.calls)
    details = MetaAdsService.sanitized_error_details(exc.value.response)
    assert details["message"] == "Invalid parameter"
    assert details["error_subcode"] == 4834011
    assert details["fbtrace_id"] == "trace-123"


def test_tokens_and_secret_like_values_are_redacted():
    details = MetaAdsService.sanitized_error_details(
        {
            "error": {
                "message": "Invalid parameter",
                "type": "OAuthException",
                "code": 100,
                "error_data": {
                    "access_token": "dummy-token",
                    "nested_value": "EAabcdefghijklmnopqrstuvwxyz1234567890",
                    "proof_value": "a" * 64,
                    "field": "campaign",
                },
                "fbtrace_id": "trace-123",
            }
        }
    )

    assert details["error_data"]["access_token"] == "<redacted>"
    assert details["error_data"]["nested_value"] == "<redacted>"
    assert details["error_data"]["proof_value"] == "<redacted>"
    assert details["error_data"]["field"] == "campaign"


def test_env_is_ignored():
    gitignore = Path(".gitignore").read_text(encoding="utf-8").splitlines()

    assert ".env" in gitignore


def test_no_activation_surface_exists():
    root = Path("src/facebook_ads")
    combined = "\n".join(path.read_text(encoding="utf-8").lower() for path in root.rglob("*.py"))

    assert "def activate" not in combined
    assert "/activate" not in combined
    assert "activate button" not in combined
    assert ">activate<" not in combined
    assert "unpause" not in combined
    assert "go_live" not in combined
    assert "go-live" not in combined
    assert '"status": "active"' not in combined
    assert "'status': 'active'" not in combined
    assert "status = \"active\"" not in combined
    assert "status = 'active'" not in combined
