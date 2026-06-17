"""Compliance checks for PitBoss Meta/Facebook ad drafts."""

from __future__ import annotations

import re
from dataclasses import dataclass, field


BANNED_OR_HIGH_RISK_PHRASES = (
    "win big",
    "guaranteed winnings",
    "guaranteed payout",
    "guaranteed payouts",
    "cash out",
    "easy money",
    "fast cash",
    "get rich",
    "real money",
    "winning money",
    "financial outcome",
    "beat the casino",
    "minors",
    "under 18",
    "under 21",
    "jackpot guaranteed",
    "risk-free",
    "risk-free gambling",
)


@dataclass(slots=True)
class ComplianceResult:
    allowed: bool
    blockers: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    banned_phrase_matches: list[str] = field(default_factory=list)
    checklist_complete: bool = False


class ComplianceReviewService:
    """Fail-closed compliance gate for casino/gaming-related Meta ad drafts."""

    checklist_fields = (
        "location_targeting_confirmed",
        "age_targeting_confirmed",
        "landing_page_reviewed",
        "offer_reviewed",
        "gambling_gaming_authorization_reviewed_if_applicable",
        "responsible_gaming_legal_disclosure_reviewed_if_applicable",
        "client_asset_logo_rights_confirmed",
    )

    def scan_text(self, values: list[str]) -> list[str]:
        haystack = "\n".join(value for value in values if value).lower()
        matches = []
        for phrase in BANNED_OR_HIGH_RISK_PHRASES:
            pattern = r"\b" + re.escape(phrase.lower()) + r"\b"
            if re.search(pattern, haystack):
                matches.append(phrase)
        return matches

    def review_plan(self, plan: dict, checklist: dict | None = None) -> ComplianceResult:
        blockers: list[str] = []
        warnings = [
            "Casino/gaming ads may require Meta authorization depending on jurisdiction and offer.",
            "Pushes must create paused entities only and require human approval before any Meta write.",
        ]
        texts = (
            list(plan.get("copy") or [])
            + list(plan.get("headlines") or plan.get("headline") or [])
            + list(plan.get("descriptions") or [])
        )
        banned = self.scan_text(texts)
        if banned:
            blockers.append("Copy contains blocked or high-risk phrase(s).")

        unapproved_assets = self._unapproved_third_party_assets(plan)
        if unapproved_assets:
            blockers.append(
                "Third-party game/logo assets require client approval: " + ", ".join(unapproved_assets) + "."
            )

        targeting = plan.get("targeting") or {}
        if not targeting.get("geo_locations"):
            blockers.append("Location targeting is required.")
        if int(targeting.get("age_min") or 0) < 21:
            blockers.append("Age targeting must be 21+ for casino/gaming drafts.")

        ads = plan.get("ads") or []
        if not any(ad.get("utm_url") for ad in ads):
            blockers.append("At least one landing page/UTM URL is required.")

        budget = plan.get("budget") or {}
        daily_budget = int(budget.get("daily_budget_cents") or 0)
        budget_cap = int(budget.get("budget_cap_cents") or 0)
        spend_guardrail = int(budget.get("account_daily_spend_guardrail_cents") or 0)
        if daily_budget <= 0:
            blockers.append("Daily budget must be greater than zero.")
        if budget_cap <= 0 or daily_budget > budget_cap:
            blockers.append("Daily budget exceeds the draft budget cap.")
        if spend_guardrail <= 0 or daily_budget > spend_guardrail:
            blockers.append("Daily budget exceeds the account-level daily spend guardrail.")

        clean_checklist = checklist or plan.get("compliance_checklist") or {}
        required_fields = tuple(plan.get("required_compliance_fields") or self.checklist_fields)
        missing = [field for field in required_fields if not clean_checklist.get(field)]
        checklist_complete = not missing
        if missing:
            blockers.append(f"Compliance checklist incomplete: {', '.join(missing)}.")

        return ComplianceResult(
            allowed=not blockers,
            blockers=blockers,
            warnings=warnings,
            banned_phrase_matches=banned,
            checklist_complete=checklist_complete,
        )

    def assert_publishable(self, plan: dict, checklist: dict | None = None) -> ComplianceResult:
        result = self.review_plan(plan, checklist)
        if not result.allowed:
            raise ValueError("; ".join(result.blockers))
        return result

    @staticmethod
    def _unapproved_third_party_assets(plan: dict) -> list[str]:
        assets = plan.get("creative_assets") or []
        unapproved = []
        for asset in assets:
            name = str(asset.get("name") or asset.get("asset_id") or "unnamed asset")
            asset_type = str(asset.get("asset_type") or "").lower()
            haystack = f"{name} {asset_type}".lower()
            requires_approval = any(
                token in haystack
                for token in ("third_party", "third-party", "game_logo", "game logo", "logo", "licensed_game")
            )
            if requires_approval and not asset.get("client_approved"):
                unapproved.append(name)
        return unapproved
