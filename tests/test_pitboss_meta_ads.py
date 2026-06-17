from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from facebook_ads.compliance import ComplianceReviewService
from facebook_ads.config import Settings
from facebook_ads.contracts import CampaignPlanInput, CreativeAsset, MetaClientConnectionInput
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


def _player_plan_input(**overrides) -> CampaignPlanInput:
    data = {
        "offer_type": "gameroom_updates",
        "campaign_objective": "OUTCOME_TRAFFIC",
        "template_key": "player_facing_gameroom_promo",
        "landing_page_url": "https://example.com/gameroom",
        "messenger_page_destination": "thread-labs-page",
        "compliance_category": "casino_gaming",
    }
    data.update(overrides)
    return _plan_input(**data)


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


def test_template_catalog_contains_b2b_and_player_facing_modes():
    service = CampaignTemplateService()

    options = {option["key"]: option["name"] for option in service.template_options()}

    assert options["b2b_operator_lead_gen"] == "PitBoss B2B casino operator lead generation"
    assert options["player_facing_gameroom_promo"] == "PitBoss Player-Facing Gameroom Promo"
    assert service.get_template("b2b_operator_lead_gen").audience_mode == "b2b_operator"
    assert service.get_template("player_facing_gameroom_promo").audience_mode == "player_facing_gameroom"


def test_player_facing_gameroom_template_preview_copy_and_specs():
    plan = CampaignTemplateService().generate_plan(_player_plan_input())

    assert plan["template"]["name"] == "PitBoss Player-Facing Gameroom Promo"
    assert plan["audience_mode"] == "player_facing_gameroom"
    assert plan["copy"] == ["Game room updates, events, and VIP-style promos. Message us to stay in the loop."]
    assert plan["headlines"] == ["Open 24/7"]
    assert plan["descriptions"] == ["Local game room updates and events."]
    assert plan["cta"] == "LEARN_MORE"
    assert plan["visual_direction"]["palette"] == (
        "Neon purple, electric blue, vivid green, and high-contrast white accents."
    )
    assert plan["visual_direction"]["primary_overlay_text"] == "OPEN 24/7"
    assert plan["visual_direction"]["secondary_overlay_text"] == "Game Room Updates"
    assert plan["visual_direction"]["cta_overlay_text"] == "Message Us"
    assert {spec["aspect_ratio"] for spec in plan["creative_specs"]} == {"4:5", "1:1", "9:16"}
    assert any("third-party game logos" in rule for rule in plan["asset_rules"])
    assert "client_asset_logo_rights_confirmed" in plan["required_compliance_fields"]


def test_player_facing_messenger_objective_uses_send_message_cta():
    plan = CampaignTemplateService().generate_plan(_player_plan_input(campaign_objective="OUTCOME_ENGAGEMENT"))

    assert plan["cta"] == "SEND_MESSAGE"
    assert {ad["cta"] for ad in plan["ads"]} == {"SEND_MESSAGE"}


def test_player_facing_payloads_remain_paused_by_default():
    plan = CampaignTemplateService().generate_plan(_player_plan_input())
    payloads = MetaAdsService(config=_config()).build_payloads(plan)

    assert payloads["campaign"]["status"] == "PAUSED"
    assert payloads["campaign"]["special_ad_categories"] == []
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


def test_send_message_cta_uses_messenger_creative_shape():
    plan = CampaignTemplateService().generate_plan(_player_plan_input(campaign_objective="OUTCOME_ENGAGEMENT"))
    creative_payload = MetaAdsService(config=_config()).build_payloads(plan)["creatives"][0]

    cta = creative_payload["object_story_spec"]["link_data"]["call_to_action"]

    assert cta == {"type": "MESSAGE_PAGE", "value": {"app_destination": "MESSENGER"}}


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


def test_player_facing_template_requires_regulated_checklist_before_approval():
    publisher = DraftPublisher(settings=_settings())
    connection = publisher.create_connection(_connection_input(), actor="tester")
    connection.connection_status = MetaClientConnectionStatus.READY
    publisher.save_partner_access_checklist(connection.id, _complete_partner_checklist(), actor="tester")
    draft = publisher.generate_draft(_player_plan_input(), actor="tester", client_connection_id=connection.id)
    incomplete = {
        field: True
        for field in draft.plan["required_compliance_fields"]
        if field != "client_asset_logo_rights_confirmed"
    }
    publisher.save_draft_checklist(draft.id, incomplete, actor="tester")
    publisher.submit_for_compliance_review(draft.id, actor="tester")

    with pytest.raises(ValueError, match="client_asset_logo_rights_confirmed"):
        publisher.approve(draft.id, actor="tester")

    completed = {field: True for field in draft.plan["required_compliance_fields"]}
    publisher.approve(draft.id, actor="tester", compliance_checklist=completed)

    assert draft.status == MetaAdsDraftStatus.APPROVED


@pytest.mark.asyncio
async def test_player_facing_push_requires_regulated_partner_access_checklist():
    publisher = DraftPublisher(settings=_settings(meta_dry_run=False))
    connection = publisher.create_connection(_connection_input(), actor="tester")
    connection.connection_status = MetaClientConnectionStatus.READY
    draft = publisher.generate_draft(_player_plan_input(), actor="tester", client_connection_id=connection.id)
    completed = {field: True for field in draft.plan["required_compliance_fields"]}
    publisher.save_draft_checklist(draft.id, completed, actor="tester")
    publisher.submit_for_compliance_review(draft.id, actor="tester")
    publisher.approve(draft.id, actor="tester")

    with pytest.raises(ValueError, match="Client Meta access checklist incomplete"):
        await publisher.push_to_meta_paused(draft.id, actor="tester")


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


@pytest.mark.parametrize(
    "phrase",
    [
        "win big",
        "guaranteed winnings",
        "cash out",
        "jackpot guaranteed",
        "easy money",
        "fast cash",
        "real money",
        "beat the casino",
        "risk-free",
        "under 18",
        "under 21",
    ],
)
def test_player_facing_banned_phrases_are_blocked(phrase):
    plan = CampaignTemplateService().generate_plan(_player_plan_input())
    plan["copy"] = [f"Come play and {phrase} tonight."]
    plan["compliance_checklist"] = {field: True for field in plan["required_compliance_fields"]}

    result = ComplianceReviewService().review_plan(plan, plan["compliance_checklist"])

    assert not result.allowed
    assert phrase in result.banned_phrase_matches


def test_unapproved_third_party_game_logo_assets_are_blocked():
    plan = CampaignTemplateService().generate_plan(
        _player_plan_input(
            creative_assets=[
                CreativeAsset(
                    asset_id="asset-1",
                    asset_type="third_party_game_logo",
                    url="https://example.com/logo.png",
                    name="Unapproved Game Logo",
                    client_approved=False,
                )
            ]
        )
    )
    plan["compliance_checklist"] = {field: True for field in plan["required_compliance_fields"]}

    result = ComplianceReviewService().review_plan(plan, plan["compliance_checklist"])

    assert not result.allowed
    assert any("Third-party game/logo assets require client approval" in blocker for blocker in result.blockers)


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
