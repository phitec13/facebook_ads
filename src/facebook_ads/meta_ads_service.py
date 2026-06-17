"""Meta Ads service for paused PitBoss draft publishing."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
from dataclasses import dataclass
from typing import Any

import httpx

from facebook_ads.config import Settings
from facebook_ads.token_storage import assert_meta_token_storage_ready_for_access_token

logger = logging.getLogger(__name__)

REQUIRED_META_SETTING_NAMES = (
    "meta_access_token",
    "meta_app_id",
    "meta_app_secret",
    "meta_business_id",
    "meta_page_id",
    "meta_ad_account_id",
)
SENSITIVE_KEYS = ("access_token", "authorization", "token", "secret", "password", "client_secret", "payment")
SECRET_LIKE_VALUE_PATTERN = re.compile(r"^(?:EA[A-Za-z0-9_-]{20,}|[A-Fa-f0-9]{32}|[A-Fa-f0-9]{64})$")


class MetaAdsConfigError(RuntimeError):
    """Raised when Meta ads configuration is missing or unsafe."""


class MetaAdsApiError(RuntimeError):
    """Raised for classified Meta API/network errors."""

    def __init__(self, message: str, *, category: str, response: dict | None = None) -> None:
        super().__init__(message)
        self.category = category
        self.response = response or {}


@dataclass(frozen=True, slots=True)
class MetaAdsConfig:
    access_token: str
    app_id: str
    app_secret: str
    business_id: str
    page_id: str
    ad_account_id: str
    pixel_id: str | None = None
    api_version: str = "v25.0"
    dry_run: bool = True
    create_ads_as_paused: bool = True
    allow_auto_activate: bool = False
    require_admin_approval: bool = True

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> "MetaAdsConfig":
        settings = settings or Settings.from_env()
        missing = [name.upper() for name in REQUIRED_META_SETTING_NAMES if not getattr(settings, name)]
        if missing:
            raise MetaAdsConfigError(f"Missing required Meta environment variable(s): {', '.join(missing)}")
        version = (settings.meta_api_version or "v25.0").strip()
        if not version.startswith("v"):
            version = f"v{version}"
        config = cls(
            access_token=settings.meta_access_token or "",
            app_id=settings.meta_app_id or "",
            app_secret=settings.meta_app_secret or "",
            business_id=settings.meta_business_id or "",
            page_id=settings.meta_page_id or "",
            ad_account_id=settings.meta_ad_account_id or "",
            pixel_id=settings.meta_pixel_id,
            api_version=version,
            dry_run=settings.meta_dry_run,
            create_ads_as_paused=settings.create_ads_as_paused,
            allow_auto_activate=settings.allow_auto_activate,
            require_admin_approval=settings.require_admin_approval,
        )
        config.validate()
        return config

    def validate(self) -> None:
        if not self.create_ads_as_paused:
            raise MetaAdsConfigError("CREATE_ADS_AS_PAUSED must remain true.")
        if self.allow_auto_activate:
            raise MetaAdsConfigError("ALLOW_AUTO_ACTIVATE must remain false.")
        if not self.require_admin_approval:
            raise MetaAdsConfigError("REQUIRE_ADMIN_APPROVAL must remain true.")

    @property
    def normalized_ad_account_id(self) -> str:
        return self.ad_account_id if self.ad_account_id.startswith("act_") else f"act_{self.ad_account_id}"


class MetaAdsService:
    """Builds, tests, and submits paused Meta Marketing API payloads."""

    def __init__(self, config: MetaAdsConfig | None = None, client: httpx.AsyncClient | None = None) -> None:
        self.config = config or MetaAdsConfig.from_settings()
        self.client = client

    @classmethod
    def from_client_connection(
        cls,
        connection: Any,
        *,
        settings: Settings | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> "MetaAdsService":
        settings = settings or Settings.from_env()
        connection_token = (getattr(connection, "access_token", None) or "").strip()
        if not connection_token and getattr(connection, "token_reference", None):
            raise MetaAdsConfigError(
                "Meta client token_reference requires a secure secret-provider lookup before API calls can run."
            )
        assert_meta_token_storage_ready_for_access_token(connection_token, settings=settings)
        access_token = (connection_token or settings.meta_access_token or "").strip()
        if not access_token:
            raise MetaAdsConfigError("Meta client connection requires an encrypted access token or internal test token.")
        config = MetaAdsConfig(
            access_token=access_token,
            app_id=settings.meta_app_id or "meta-app-id-configured-outside-connection",
            app_secret=settings.meta_app_secret or "meta-app-secret-configured-outside-connection",
            business_id=getattr(connection, "business_id"),
            page_id=getattr(connection, "page_id"),
            ad_account_id=getattr(connection, "ad_account_id"),
            pixel_id=getattr(connection, "pixel_id", None),
            api_version=getattr(connection, "api_version", None) or settings.meta_api_version or "v25.0",
            dry_run=settings.meta_dry_run,
            create_ads_as_paused=settings.create_ads_as_paused,
            allow_auto_activate=settings.allow_auto_activate,
            require_admin_approval=settings.require_admin_approval,
        )
        config.validate()
        return cls(config=config, client=client)

    async def run_connection_tests(self) -> dict[str, Any]:
        """Run read-only Graph API checks for user, ad account, and Page access."""
        checks = {
            "me": "/me",
            "ad_account": f"/{self.config.normalized_ad_account_id}",
            "page": f"/{self.config.page_id}",
        }
        if self.config.pixel_id:
            checks["pixel"] = f"/{self.config.pixel_id}"
        results: dict[str, Any] = {}
        for name, path in checks.items():
            try:
                results[name] = {"ok": True, "response": await self._get(path)}
            except MetaAdsApiError as exc:
                results[name] = {"ok": False, "category": exc.category, "message": str(exc)}
        return {"ok": all(result["ok"] for result in results.values()), "checks": results}

    def build_payloads(self, plan: dict) -> dict[str, Any]:
        campaign_payload = {
            "name": plan["campaign_name"],
            "objective": plan["objective"],
            "status": "PAUSED",
            "special_ad_categories": self._special_ad_categories(plan),
            "is_adset_budget_sharing_enabled": False,
        }
        adset_payload = {
            "name": plan["ad_set_name"],
            "campaign_id": "<campaign_id>",
            "daily_budget": plan["budget"]["daily_budget_cents"],
            "billing_event": "IMPRESSIONS",
            "optimization_goal": self._optimization_goal(plan["objective"]),
            "bid_strategy": "LOWEST_COST_WITHOUT_CAP",
            "start_time": plan.get("start_date"),
            "end_time": plan.get("end_date"),
            "targeting": self._meta_targeting(plan),
            "status": "PAUSED",
        }
        if self.config.pixel_id:
            adset_payload["promoted_object"] = {"pixel_id": self.config.pixel_id}
        creatives = []
        ads = []
        for ad in plan.get("ads", []):
            call_to_action = {"type": ad["cta"], "value": {"link": ad["utm_url"]}}
            if ad["cta"] in {"MESSAGE_PAGE", "SEND_MESSAGE"}:
                call_to_action = {"type": "MESSAGE_PAGE", "value": {"app_destination": "MESSENGER"}}
            creatives.append(
                {
                    "name": f"{ad['name']} | creative",
                    "status": "PAUSED",
                    "object_story_spec": {
                        "page_id": self.config.page_id,
                        "link_data": {
                            "link": ad["utm_url"],
                            "message": ad["primary_text"],
                            "name": ad["headline"],
                            "description": ad["description"],
                            "call_to_action": call_to_action,
                        },
                    },
                }
            )
            ads.append(
                {
                    "name": ad["name"],
                    "adset_id": "<adset_id>",
                    "creative": {"creative_id": "<creative_id>"},
                    "status": "PAUSED",
                }
            )
        payloads = {
            "connection": {
                "ad_account_id": self.config.normalized_ad_account_id,
                "page_id": self.config.page_id,
                "pixel_id": self.config.pixel_id,
                "api_version": self.config.api_version,
            },
            "campaign": campaign_payload,
            "adset": adset_payload,
            "creatives": creatives,
            "ads": ads,
        }
        self._enforce_payloads_paused(payloads)
        return payloads

    async def dry_run(self, plan: dict) -> dict[str, Any]:
        payloads = self.build_payloads(plan)
        logger.info(
            "meta_ads_dry_run_payloads_generated",
            extra={"campaign_name": payloads["campaign"]["name"], "ad_count": len(payloads["ads"])},
        )
        return {"dry_run": True, "payloads": payloads, "meta_ids": {}}

    async def push_paused(self, plan: dict) -> dict[str, Any]:
        payloads = self.build_payloads(plan)
        if self.config.dry_run:
            return await self.dry_run(plan)

        campaign = await self._post(f"/{self.config.normalized_ad_account_id}/campaigns", payloads["campaign"])
        campaign_id = campaign["id"]
        adset_payload = {**payloads["adset"], "campaign_id": campaign_id}
        adset = await self._post(f"/{self.config.normalized_ad_account_id}/adsets", adset_payload)
        adset_id = adset["id"]

        creative_ids = []
        ad_ids = []
        for creative_payload, ad_payload in zip(payloads["creatives"], payloads["ads"], strict=True):
            creative = await self._post(
                f"/{self.config.normalized_ad_account_id}/adcreatives",
                self._adcreative_post_payload(creative_payload),
            )
            creative_id = creative["id"]
            creative_ids.append(creative_id)
            created_ad = await self._post(
                f"/{self.config.normalized_ad_account_id}/ads",
                {**ad_payload, "adset_id": adset_id, "creative": {"creative_id": creative_id}},
            )
            ad_ids.append(created_ad["id"])

        logger.info("meta_ads_pushed_paused", extra={"campaign_id": campaign_id, "ad_count": len(ad_ids)})
        return {
            "dry_run": False,
            "payloads": payloads,
            "meta_ids": {
                "campaign_id": campaign_id,
                "adset_ids": [adset_id],
                "creative_ids": creative_ids,
                "ad_ids": ad_ids,
            },
        }

    async def _get(self, path: str) -> dict:
        return await self._request("GET", path, {"fields": "id,name"})

    async def _post(self, path: str, payload: dict) -> dict:
        return await self._request("POST", path, payload)

    async def _request(self, method: str, path: str, payload: dict) -> dict:
        url = f"https://graph.facebook.com/{self.config.api_version}{path}"
        params_or_data = self._request_payload(payload)
        owns_client = self.client is None
        client = self.client or httpx.AsyncClient(timeout=30)
        try:
            if method == "GET":
                response = await client.get(url, params=params_or_data)
            else:
                response = await client.post(url, data=params_or_data)
            body = response.json()
        except httpx.RequestError as exc:
            raise MetaAdsApiError("Network failure while calling Meta API.", category="network_failure") from exc
        finally:
            if owns_client:
                await client.aclose()

        if response.status_code == 429:
            raise MetaAdsApiError("Meta API rate limit reached.", category="rate_limit", response=self._redact(body))
        if response.status_code >= 400 or (isinstance(body, dict) and "error" in body):
            error = body.get("error") if isinstance(body, dict) else {}
            category = self._classify_error(error)
            raise MetaAdsApiError(
                self._friendly_error_message(category, error),
                category=category,
                response=self._redact(body),
            )
        return self._redact(body)

    def _request_payload(self, payload: dict) -> dict:
        params_or_data = {**payload, "access_token": self.config.access_token}
        if self.config.app_secret:
            params_or_data["appsecret_proof"] = hmac.new(
                self.config.app_secret.encode(),
                msg=self.config.access_token.encode(),
                digestmod=hashlib.sha256,
            ).hexdigest()
        return self._encode_form_payload(params_or_data)

    @classmethod
    def _encode_form_payload(cls, payload: dict) -> dict:
        encoded = {}
        for key, value in payload.items():
            if value is None:
                continue
            encoded[key] = cls._encode_form_value(value)
        return encoded

    @staticmethod
    def _encode_form_value(value: Any) -> Any:
        if isinstance(value, (dict, list)):
            return json.dumps(value, separators=(",", ":"))
        if isinstance(value, bool):
            return "true" if value else "false"
        return value

    @classmethod
    def sanitized_error_details(cls, response: dict | None) -> dict[str, Any]:
        error = (response or {}).get("error") if isinstance(response, dict) else {}
        if not isinstance(error, dict):
            return {}
        safe_fields = (
            "message",
            "type",
            "code",
            "error_subcode",
            "error_user_title",
            "error_user_msg",
            "error_data",
            "fbtrace_id",
        )
        return {field: cls._redact(error[field]) for field in safe_fields if field in error}

    @staticmethod
    def _enforce_payloads_paused(payloads: dict) -> None:
        candidates = [payloads["campaign"], payloads["adset"], *payloads["creatives"], *payloads["ads"]]
        if any(payload.get("status") != "PAUSED" for payload in candidates):
            raise ValueError("Meta campaigns, ad sets, creatives, and ads must be created as PAUSED.")

    @staticmethod
    def _adcreative_post_payload(payload: dict) -> dict:
        post_payload = dict(payload)
        post_payload.pop("status", None)
        return post_payload

    @staticmethod
    def _special_ad_categories(plan: dict) -> list[str]:
        category = str(plan.get("compliance_category") or "").lower()
        if any(token in category for token in ("credit", "employment", "housing")):
            return [category.upper()]
        return []

    @staticmethod
    def _optimization_goal(objective: str) -> str:
        objective = objective.upper()
        if "MESSAGE" in objective or "ENGAGEMENT" in objective:
            return "CONVERSATIONS"
        if "LEAD" in objective:
            return "LEAD_GENERATION"
        return "LINK_CLICKS"

    @staticmethod
    def _meta_targeting(plan: dict) -> dict:
        targeting = dict(plan.get("targeting") or {})
        targeting.pop("targeting_assumptions", None)
        targeting.pop("segments", None)
        targeting.setdefault("age_min", 21)
        return targeting

    @staticmethod
    def _classify_error(error: Any) -> str:
        code = str((error or {}).get("code", ""))
        subcode = str((error or {}).get("error_subcode", ""))
        message = str((error or {}).get("message", "")).lower()
        error_type = str((error or {}).get("type", "")).lower()
        if code in {"190", "463", "467"} or "oauth" in error_type or "token" in message:
            return "oauth_error"
        if code in {"10", "200"} or "permission" in message:
            return "missing_permissions"
        if "invalid id" in message or "unsupported get request" in message or "does not exist" in message:
            return "invalid_id"
        if "ad account" in message or "act_" in message:
            return "invalid_ad_account"
        if "policy" in message or "gambling" in message or "authorization" in message:
            return "policy_error"
        if code in {"4", "17", "32", "613"} or "rate" in message or "too many" in message:
            return "rate_limit"
        if subcode:
            return "meta_api_error_with_subcode"
        return "meta_api_error"

    @staticmethod
    def _friendly_error_message(category: str, error: dict) -> str:
        messages = {
            "oauth_error": "Meta OAuth token error. Reconnect or refresh the system user token.",
            "missing_permissions": "Meta API permissions are missing. Confirm ads, page, and ad account access.",
            "invalid_id": "Meta returned an invalid ID error. Confirm business, Page, and ad account IDs.",
            "invalid_ad_account": "Meta ad account ID is invalid or inaccessible to this token.",
            "policy_error": "Meta returned a policy-related error. Confirm gaming authorization and ad content.",
            "rate_limit": "Meta API rate limit reached. Retry later.",
            "network_failure": "Network failure while calling Meta API.",
        }
        return messages.get(category, f"Meta API error: {(error or {}).get('message', 'unknown error')}")

    @staticmethod
    def _redact(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: ("<redacted>" if any(s in key.lower() for s in SENSITIVE_KEYS) else MetaAdsService._redact(val))
                for key, val in value.items()
            }
        if isinstance(value, list):
            return [MetaAdsService._redact(item) for item in value]
        if isinstance(value, str) and SECRET_LIKE_VALUE_PATTERN.fullmatch(value):
            return "<redacted>"
        return value
