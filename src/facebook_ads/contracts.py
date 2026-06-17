"""Typed contracts for PitBoss draft generation."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime


@dataclass(slots=True)
class CreativeAsset:
    asset_id: str
    asset_type: str
    url: str
    name: str | None = None
    client_approved: bool = False
    rights_note: str | None = None


@dataclass(slots=True)
class CampaignPlanInput:
    client_name: str
    casino_location: str
    offer_type: str
    campaign_objective: str
    daily_budget_cents: int
    start_date: date
    end_date: date
    landing_page_url: str
    messenger_page_destination: str | None = None
    compliance_category: str = "casino_gaming"
    target_radius_miles: int = 25
    creative_assets: list[CreativeAsset] = field(default_factory=list)
    template_key: str = "b2b_operator_lead_gen"
    budget_cap_cents: int | None = None
    account_daily_spend_guardrail_cents: int | None = None
    location_name: str | None = None


@dataclass(slots=True)
class MetaClientConnectionInput:
    client_name: str
    business_id: str
    ad_account_id: str
    page_id: str
    business_name: str | None = None
    ad_account_name: str | None = None
    page_name: str | None = None
    instagram_account_id: str | None = None
    pixel_id: str | None = None
    api_version: str = "v25.0"
    access_token: str | None = None
    token_reference: str | None = None
    token_expires_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class TemplateContent:
    key: str
    name: str
    default_objective: str
    primary_texts: tuple[str, ...]
    headlines: tuple[str, ...]
    descriptions: tuple[str, ...]
    cta: str
    audience_mode: str = "b2b_operator"
    required_compliance_fields: tuple[str, ...] = ()
    visual_direction: dict[str, object] | None = None
    creative_specs: tuple[dict[str, str], ...] = ()
    asset_rules: tuple[str, ...] = ()
    regulated: bool = True
