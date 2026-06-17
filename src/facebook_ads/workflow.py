"""Standalone in-memory PitBoss draft workflow."""

from __future__ import annotations

import itertools
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from facebook_ads.compliance import ComplianceReviewService
from facebook_ads.config import Settings
from facebook_ads.contracts import CampaignPlanInput, MetaClientConnectionInput
from facebook_ads.meta_ads_service import MetaAdsApiError, MetaAdsConfigError, MetaAdsService
from facebook_ads.states import MetaAdsDraftStatus, MetaClientConnectionStatus
from facebook_ads.template_service import CampaignTemplateService
from facebook_ads.token_storage import assert_meta_token_storage_ready_for_access_token


PARTNER_ACCESS_CHECKLIST_FIELDS = (
    "client_controls_meta_business",
    "client_page_connected",
    "ad_account_active",
    "payment_method_exists",
    "thread_labs_partner_or_token_access_confirmed",
    "required_permissions_confirmed",
    "business_verification_reviewed",
    "gambling_gaming_authorization_reviewed_if_applicable",
    "page_ad_account_restrictions_reviewed",
    "responsible_gaming_legal_review_completed_if_applicable",
)

REGULATED_CATEGORY_TOKENS = ("casino", "gambling", "gaming", "sportsbook", "betting")


@dataclass(slots=True)
class AuditLogEntry:
    action: str
    actor: str
    detail: str
    metadata_json: dict[str, Any] | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(slots=True)
class MetaClientConnection:
    id: int
    client_name: str
    business_id: str
    ad_account_id: str
    page_id: str
    api_version: str = "v25.0"
    access_token: str | None = None
    token_reference: str | None = None
    pixel_id: str | None = None
    business_name: str | None = None
    ad_account_name: str | None = None
    page_name: str | None = None
    instagram_account_id: str | None = None
    token_expires_at: datetime | None = None
    connection_status: MetaClientConnectionStatus = MetaClientConnectionStatus.DRAFT
    partner_access_checklist: dict[str, bool] = field(default_factory=dict)
    last_connection_test_result: dict[str, Any] | None = None
    audit_logs: list[AuditLogEntry] = field(default_factory=list)


@dataclass(slots=True)
class MetaAdsDraft:
    id: int
    client_connection: MetaClientConnection
    status: MetaAdsDraftStatus
    client_name: str
    campaign_name: str
    ad_set_name: str
    plan: dict[str, Any]
    compliance_checklist: dict[str, bool]
    compliance_result: dict[str, Any]
    created_by: str
    meta_payloads: dict[str, Any] | None = None
    meta_campaign_id: str | None = None
    meta_adset_ids: list[str] | None = None
    meta_creative_ids: list[str] | None = None
    meta_ad_ids: list[str] | None = None
    approved_by: str | None = None
    pushed_by: str | None = None
    audit_logs: list[AuditLogEntry] = field(default_factory=list)


class DraftPublisher:
    """Coordinates client setup, draft generation, approval, dry-run, and paused push."""

    checklist_fields = PARTNER_ACCESS_CHECKLIST_FIELDS

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        template_service: CampaignTemplateService | None = None,
        compliance_service: ComplianceReviewService | None = None,
        meta_ads_service: MetaAdsService | None = None,
    ) -> None:
        self.settings = settings or Settings.from_env()
        self.template_service = template_service or CampaignTemplateService()
        self.compliance_service = compliance_service or ComplianceReviewService()
        self.meta_ads_service = meta_ads_service
        self._connection_ids = itertools.count(1)
        self._draft_ids = itertools.count(1)
        self.connections: dict[int, MetaClientConnection] = {}
        self.drafts: dict[int, MetaAdsDraft] = {}

    def create_connection(self, data: MetaClientConnectionInput, *, actor: str) -> MetaClientConnection:
        access_token = self._clean_optional(data.access_token)
        assert_meta_token_storage_ready_for_access_token(access_token, settings=self.settings)
        connection = MetaClientConnection(
            id=next(self._connection_ids),
            client_name=self._required_text("Client name", data.client_name),
            business_id=self._numeric_id("Business ID", data.business_id),
            business_name=self._clean_optional(data.business_name),
            ad_account_id=self.normalize_ad_account_id(data.ad_account_id),
            ad_account_name=self._clean_optional(data.ad_account_name),
            page_id=self._numeric_id("Page ID", data.page_id),
            page_name=self._clean_optional(data.page_name),
            instagram_account_id=self._optional_numeric_id("Instagram account ID", data.instagram_account_id),
            pixel_id=self._optional_numeric_id("Pixel ID", data.pixel_id),
            api_version=self._normalize_api_version(data.api_version),
            access_token=access_token,
            token_reference=self._clean_optional(data.token_reference),
            token_expires_at=data.token_expires_at,
            partner_access_checklist=self.default_partner_access_checklist(),
        )
        self.connections[connection.id] = connection
        self._audit_connection(connection, actor=actor, action="client_connection_created", detail="Created connection.")
        return connection

    async def run_connection_test(self, connection_id: int, *, actor: str, client: Any | None = None) -> MetaClientConnection:
        connection = self.require_connection(connection_id)
        service = MetaAdsService.from_client_connection(connection, settings=self.settings, client=client)
        try:
            result = await service.run_connection_tests()
        except MetaAdsApiError as exc:
            result = {"ok": False, "checks": {}, "category": exc.category, "message": str(exc)}
        result = MetaAdsService._redact(result)
        connection.last_connection_test_result = result
        connection.connection_status = MetaClientConnectionStatus.READY if result.get("ok") else MetaClientConnectionStatus.FAILED
        self._audit_connection(
            connection,
            actor=actor,
            action="connection_test_run",
            detail="Ran Meta connection test.",
            metadata_json=result,
        )
        return connection

    def save_partner_access_checklist(self, connection_id: int, values: dict[str, Any], *, actor: str) -> MetaClientConnection:
        connection = self.require_connection(connection_id)
        connection.partner_access_checklist = self.clean_partner_access_checklist(values)
        self._audit_connection(connection, actor=actor, action="client_connection_edited", detail="Updated checklist.")
        return connection

    def generate_draft(self, data: CampaignPlanInput, *, actor: str, client_connection_id: int) -> MetaAdsDraft:
        connection = self.require_connection(client_connection_id)
        if connection.connection_status in {MetaClientConnectionStatus.ARCHIVED, MetaClientConnectionStatus.REVOKED}:
            raise ValueError("Archived or revoked Meta client connections cannot generate drafts.")
        data.client_name = connection.client_name
        plan = self.template_service.generate_plan(data)
        plan["meta_connection"] = {
            "connection_id": connection.id,
            "client_name": connection.client_name,
            "ad_account_id": connection.ad_account_id,
            "page_id": connection.page_id,
            "pixel_id": connection.pixel_id,
            "api_version": connection.api_version,
        }
        compliance = self.compliance_service.review_plan(plan, plan["compliance_checklist"])
        draft = MetaAdsDraft(
            id=next(self._draft_ids),
            client_connection=connection,
            status=MetaAdsDraftStatus.DRAFT,
            client_name=connection.client_name,
            campaign_name=plan["campaign_name"],
            ad_set_name=plan["ad_set_name"],
            plan=plan,
            compliance_checklist=plan["compliance_checklist"],
            compliance_result=self._compliance_dict(compliance),
            created_by=actor,
        )
        self.drafts[draft.id] = draft
        self._audit_draft(draft, actor=actor, action="generated", detail="Generated PitBoss Meta ads draft.")
        return draft

    def save_draft_checklist(self, draft_id: int, values: dict[str, Any], *, actor: str) -> MetaAdsDraft:
        draft = self.require_draft(draft_id)
        if draft.status not in {MetaAdsDraftStatus.DRAFT, MetaAdsDraftStatus.COMPLIANCE_REVIEW}:
            raise ValueError(f"Draft cannot be edited from status {draft.status}.")
        draft.compliance_checklist = self._clean_compliance_checklist(values, draft.plan)
        draft.plan = {**draft.plan, "compliance_checklist": draft.compliance_checklist}
        draft.compliance_result = self._compliance_dict(
            self.compliance_service.review_plan(draft.plan, draft.compliance_checklist)
        )
        self._audit_draft(draft, actor=actor, action="edited", detail="Saved compliance checklist.")
        return draft

    def submit_for_compliance_review(self, draft_id: int, *, actor: str) -> MetaAdsDraft:
        draft = self.require_draft(draft_id)
        if draft.status != MetaAdsDraftStatus.DRAFT:
            raise ValueError(f"Draft cannot be submitted from status {draft.status}.")
        draft.compliance_result = self._compliance_dict(
            self.compliance_service.review_plan(draft.plan, draft.compliance_checklist)
        )
        draft.status = MetaAdsDraftStatus.COMPLIANCE_REVIEW
        self._audit_draft(draft, actor=actor, action="compliance_reviewed", detail="Submitted for compliance review.")
        return draft

    def approve(self, draft_id: int, *, actor: str, compliance_checklist: dict[str, bool] | None = None) -> MetaAdsDraft:
        draft = self.require_draft(draft_id)
        if draft.status != MetaAdsDraftStatus.COMPLIANCE_REVIEW:
            raise ValueError(f"Draft cannot be approved from status {draft.status}.")
        if compliance_checklist is not None:
            draft.compliance_checklist = self._clean_compliance_checklist(compliance_checklist, draft.plan)
            draft.plan = {**draft.plan, "compliance_checklist": draft.compliance_checklist}
        result = self.compliance_service.assert_publishable(draft.plan, draft.compliance_checklist)
        draft.compliance_result = self._compliance_dict(result)
        draft.status = MetaAdsDraftStatus.APPROVED
        draft.approved_by = actor
        self._audit_draft(draft, actor=actor, action="approved", detail="Approved for paused Meta push.")
        return draft

    async def run_dry_run(self, draft_id: int, *, actor: str) -> MetaAdsDraft:
        draft = self.require_draft(draft_id)
        result = await self._meta_service(draft).dry_run(draft.plan)
        draft.meta_payloads = result["payloads"]
        self._audit_draft(draft, actor=actor, action="dry_run_completed", detail="Generated dry-run payloads.")
        return draft

    async def push_to_meta_paused(self, draft_id: int, *, actor: str) -> MetaAdsDraft:
        draft = self.require_draft(draft_id)
        if draft.status != MetaAdsDraftStatus.APPROVED:
            raise ValueError("Draft must be approved before pushing to Meta.")
        self.compliance_service.assert_publishable(draft.plan, draft.compliance_checklist)
        self.assert_ready_for_push(draft.client_connection, compliance_category=draft.plan["compliance_category"])
        meta_service = self._meta_service(draft)
        if not meta_service.config.require_admin_approval:
            raise MetaAdsConfigError("REQUIRE_ADMIN_APPROVAL must remain true.")
        if meta_service.config.dry_run:
            raise MetaAdsConfigError("META_DRY_RUN blocks Push to Meta. Run dry_run to inspect payloads.")
        try:
            result = await meta_service.push_paused(draft.plan)
        except MetaAdsApiError as exc:
            self._audit_draft(
                draft,
                actor=actor,
                action="push_failed",
                detail=str(exc),
                metadata_json={"category": exc.category, "response": exc.response},
            )
            raise
        draft.meta_payloads = result.get("payloads")
        ids = result.get("meta_ids") or {}
        draft.meta_campaign_id = ids.get("campaign_id")
        draft.meta_adset_ids = ids.get("adset_ids")
        draft.meta_creative_ids = ids.get("creative_ids")
        draft.meta_ad_ids = ids.get("ad_ids")
        draft.status = MetaAdsDraftStatus.PUSHED_TO_META_PAUSED
        draft.pushed_by = actor
        self._audit_draft(draft, actor=actor, action="pushed_to_meta_paused", detail="Pushed paused entities to Meta.")
        return draft

    def require_connection(self, connection_id: int) -> MetaClientConnection:
        try:
            return self.connections[connection_id]
        except KeyError as exc:
            raise ValueError("PitBoss Meta client connection not found.") from exc

    def require_draft(self, draft_id: int) -> MetaAdsDraft:
        try:
            return self.drafts[draft_id]
        except KeyError as exc:
            raise ValueError("PitBoss Meta ads draft not found.") from exc

    def assert_ready_for_push(self, connection: MetaClientConnection, *, compliance_category: str) -> None:
        if connection.connection_status != MetaClientConnectionStatus.READY:
            raise ValueError("Meta client connection must be ready before pushing.")
        if self.is_regulated_category(compliance_category) and not self.partner_checklist_complete(connection):
            raise ValueError("Client Meta access checklist incomplete for regulated campaign type.")

    def partner_checklist_complete(self, connection: MetaClientConnection) -> bool:
        checklist = connection.partner_access_checklist or {}
        return all(bool(checklist.get(field)) for field in self.checklist_fields)

    @classmethod
    def clean_partner_access_checklist(cls, values: dict[str, Any] | None) -> dict[str, bool]:
        values = values or {}
        return {field: bool(values.get(field)) for field in cls.checklist_fields}

    @classmethod
    def default_partner_access_checklist(cls) -> dict[str, bool]:
        return {field: False for field in cls.checklist_fields}

    @staticmethod
    def normalize_ad_account_id(value: str) -> str:
        raw = (value or "").strip()
        account_id = raw[4:] if raw.startswith("act_") else raw
        if not re.fullmatch(r"\d{4,30}", account_id):
            raise ValueError("Ad Account ID must be numeric and may optionally start with act_.")
        return f"act_{account_id}"

    @staticmethod
    def is_regulated_category(value: str | None) -> bool:
        category = (value or "").lower()
        return any(token in category for token in REGULATED_CATEGORY_TOKENS)

    def _meta_service(self, draft: MetaAdsDraft) -> MetaAdsService:
        return self.meta_ads_service or MetaAdsService.from_client_connection(draft.client_connection, settings=self.settings)

    def _audit_connection(
        self,
        connection: MetaClientConnection,
        *,
        actor: str,
        action: str,
        detail: str,
        metadata_json: dict[str, Any] | None = None,
    ) -> None:
        connection.audit_logs.append(
            AuditLogEntry(action=action, actor=actor, detail=detail, metadata_json=MetaAdsService._redact(metadata_json))
        )

    def _audit_draft(
        self,
        draft: MetaAdsDraft,
        *,
        actor: str,
        action: str,
        detail: str,
        metadata_json: dict[str, Any] | None = None,
    ) -> None:
        draft.audit_logs.append(
            AuditLogEntry(action=action, actor=actor, detail=detail, metadata_json=MetaAdsService._redact(metadata_json))
        )

    @staticmethod
    def _clean_compliance_checklist(values: dict[str, Any], plan: dict[str, Any] | None = None) -> dict[str, bool]:
        plan_fields = tuple((plan or {}).get("required_compliance_fields") or ())
        fields = tuple(dict.fromkeys((*ComplianceReviewService.checklist_fields, *plan_fields)))
        return {field: bool(values.get(field)) for field in fields}

    @staticmethod
    def _compliance_dict(result: Any) -> dict[str, Any]:
        return {
            "allowed": result.allowed,
            "blockers": result.blockers,
            "warnings": result.warnings,
            "banned_phrase_matches": result.banned_phrase_matches,
            "checklist_complete": result.checklist_complete,
        }

    @staticmethod
    def _numeric_id(label: str, value: str | None) -> str:
        raw = (value or "").strip()
        if not re.fullmatch(r"\d{4,30}", raw):
            raise ValueError(f"{label} must be a numeric Meta ID.")
        return raw

    @classmethod
    def _optional_numeric_id(cls, label: str, value: str | None) -> str | None:
        raw = cls._clean_optional(value)
        if raw is None:
            return None
        return cls._numeric_id(label, raw)

    @staticmethod
    def _required_text(label: str, value: str | None) -> str:
        raw = (value or "").strip()
        if not raw:
            raise ValueError(f"{label} is required.")
        return raw

    @staticmethod
    def _clean_optional(value: str | None) -> str | None:
        raw = (value or "").strip()
        return raw or None

    @staticmethod
    def _normalize_api_version(value: str | None) -> str:
        raw = (value or "v25.0").strip()
        if raw and not raw.startswith("v"):
            raw = f"v{raw}"
        if not re.fullmatch(r"v\d{1,2}\.\d{1,2}", raw):
            raise ValueError("Meta API version must look like v25.0.")
        return raw
