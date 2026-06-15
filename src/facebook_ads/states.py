"""Lifecycle states for the standalone PitBoss draft publisher."""

from __future__ import annotations

from enum import StrEnum


class MetaClientConnectionStatus(StrEnum):
    DRAFT = "draft"
    NEEDS_ASSETS = "needs_assets"
    READY = "ready"
    FAILED = "failed"
    REVOKED = "revoked"
    ARCHIVED = "archived"


class MetaAdsDraftStatus(StrEnum):
    DRAFT = "draft"
    COMPLIANCE_REVIEW = "compliance_review"
    APPROVED = "approved"
    PUSHED_TO_META_PAUSED = "pushed_to_meta_paused"
    REJECTED = "rejected"
    ARCHIVED = "archived"

