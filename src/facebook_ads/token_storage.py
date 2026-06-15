"""Token storage guardrails for production Meta client connections."""

from __future__ import annotations

from cryptography.fernet import Fernet

from facebook_ads.config import Settings


META_TOKEN_STORAGE_NOT_CONFIGURED = (
    "Meta access token storage is not configured. Set TOKEN_ENCRYPTION_KEY before saving client tokens."
)


def meta_token_storage_configured(settings: Settings | None = None) -> bool:
    """Return True only when TOKEN_ENCRYPTION_KEY is present and Fernet-valid."""
    settings = settings or Settings.from_env()
    raw_key = (settings.token_encryption_key or "").strip()
    if not raw_key:
        return False
    try:
        Fernet(raw_key.encode())
    except Exception:
        return False
    return True


def assert_meta_token_storage_ready_for_access_token(
    access_token: str | None,
    *,
    settings: Settings | None = None,
) -> None:
    """Block production token storage/use unless encryption is configured."""
    if not (access_token or "").strip():
        return
    settings = settings or Settings.from_env()
    if not settings.is_production:
        return
    if not meta_token_storage_configured(settings):
        raise ValueError(META_TOKEN_STORAGE_NOT_CONFIGURED)

