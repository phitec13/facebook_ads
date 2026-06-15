"""Environment configuration for the standalone PitBoss Facebook Ads package."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _bool_from_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True, slots=True)
class Settings:
    app_env: str = "development"
    token_encryption_key: str | None = None
    meta_access_token: str | None = None
    meta_app_id: str | None = None
    meta_app_secret: str | None = None
    meta_business_id: str | None = None
    meta_ad_account_id: str | None = None
    meta_page_id: str | None = None
    meta_pixel_id: str | None = None
    meta_api_version: str = "v25.0"
    meta_dry_run: bool = True
    create_ads_as_paused: bool = True
    allow_auto_activate: bool = False
    require_admin_approval: bool = True
    meta_smoke_landing_url: str | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            app_env=os.getenv("APP_ENV", "development"),
            token_encryption_key=os.getenv("TOKEN_ENCRYPTION_KEY"),
            meta_access_token=os.getenv("META_ACCESS_TOKEN"),
            meta_app_id=os.getenv("META_APP_ID"),
            meta_app_secret=os.getenv("META_APP_SECRET"),
            meta_business_id=os.getenv("META_BUSINESS_ID"),
            meta_ad_account_id=os.getenv("META_AD_ACCOUNT_ID"),
            meta_page_id=os.getenv("META_PAGE_ID"),
            meta_pixel_id=os.getenv("META_PIXEL_ID") or None,
            meta_api_version=os.getenv("META_API_VERSION", "v25.0"),
            meta_dry_run=_bool_from_env("META_DRY_RUN", True),
            create_ads_as_paused=_bool_from_env("CREATE_ADS_AS_PAUSED", True),
            allow_auto_activate=_bool_from_env("ALLOW_AUTO_ACTIVATE", False),
            require_admin_approval=_bool_from_env("REQUIRE_ADMIN_APPROVAL", True),
            meta_smoke_landing_url=os.getenv("META_SMOKE_LANDING_URL"),
        )

    @property
    def is_production(self) -> bool:
        return self.app_env.strip().lower() == "production"

