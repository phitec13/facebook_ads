"""Standalone PitBoss Meta Ads draft schema reference.

Revision ID: pbmetaads20260611
Create Date: 2026-06-11
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "pbmetaads20260611"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pitboss_meta_client_connections",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("client_name", sa.String(length=200), nullable=False),
        sa.Column("business_id", sa.String(length=100), nullable=False),
        sa.Column("business_name", sa.String(length=200), nullable=True),
        sa.Column("ad_account_id", sa.String(length=100), nullable=False),
        sa.Column("ad_account_name", sa.String(length=200), nullable=True),
        sa.Column("page_id", sa.String(length=100), nullable=False),
        sa.Column("page_name", sa.String(length=200), nullable=True),
        sa.Column("instagram_account_id", sa.String(length=100), nullable=True),
        sa.Column("pixel_id", sa.String(length=100), nullable=True),
        sa.Column("api_version", sa.String(length=20), nullable=False),
        sa.Column("access_token", sa.Text(), nullable=True),
        sa.Column("token_reference", sa.String(length=255), nullable=True),
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "connection_status",
            sa.Enum("draft", "needs_assets", "ready", "failed", "revoked", "archived", native_enum=False),
            nullable=False,
        ),
        sa.Column("partner_access_checklist", sa.JSON(), nullable=False),
        sa.Column("last_connection_test_result", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_pitboss_meta_client_connections_status", "pitboss_meta_client_connections", ["connection_status"])
    op.create_index("ix_pitboss_meta_client_connections_client", "pitboss_meta_client_connections", ["client_name"])
    op.create_index("ix_pitboss_meta_client_connections_ad_account_id", "pitboss_meta_client_connections", ["ad_account_id"])
    op.create_index("ix_pitboss_meta_client_connections_page_id", "pitboss_meta_client_connections", ["page_id"])

    op.create_table(
        "pitboss_meta_ads_drafts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("client_connection_id", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum("draft", "compliance_review", "approved", "pushed_to_meta_paused", "rejected", "archived", native_enum=False),
            nullable=False,
        ),
        sa.Column("client_name", sa.String(length=200), nullable=False),
        sa.Column("campaign_name", sa.String(length=255), nullable=False),
        sa.Column("ad_set_name", sa.String(length=255), nullable=False),
        sa.Column("plan", sa.JSON(), nullable=False),
        sa.Column("meta_payloads", sa.JSON(), nullable=True),
        sa.Column("compliance_checklist", sa.JSON(), nullable=False),
        sa.Column("compliance_result", sa.JSON(), nullable=False),
        sa.Column("meta_campaign_id", sa.String(length=100), nullable=True),
        sa.Column("meta_adset_ids", sa.JSON(), nullable=True),
        sa.Column("meta_creative_ids", sa.JSON(), nullable=True),
        sa.Column("meta_ad_ids", sa.JSON(), nullable=True),
        sa.Column("approved_by", sa.String(length=120), nullable=True),
        sa.Column("pushed_by", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["client_connection_id"], ["pitboss_meta_client_connections.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_pitboss_meta_ads_drafts_connection", "pitboss_meta_ads_drafts", ["client_connection_id"])
    op.create_index("ix_pitboss_meta_ads_drafts_status", "pitboss_meta_ads_drafts", ["status"])
    op.create_index("ix_pitboss_meta_ads_drafts_client", "pitboss_meta_ads_drafts", ["client_name"])

    op.create_table(
        "pitboss_meta_ads_audit_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("draft_id", sa.Integer(), nullable=True),
        sa.Column("client_connection_id", sa.Integer(), nullable=True),
        sa.Column("actor", sa.String(length=120), nullable=False),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["draft_id"], ["pitboss_meta_ads_drafts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["client_connection_id"], ["pitboss_meta_client_connections.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("pitboss_meta_ads_audit_logs")
    op.drop_index("ix_pitboss_meta_ads_drafts_client", table_name="pitboss_meta_ads_drafts")
    op.drop_index("ix_pitboss_meta_ads_drafts_status", table_name="pitboss_meta_ads_drafts")
    op.drop_index("ix_pitboss_meta_ads_drafts_connection", table_name="pitboss_meta_ads_drafts")
    op.drop_table("pitboss_meta_ads_drafts")
    op.drop_index("ix_pitboss_meta_client_connections_page_id", table_name="pitboss_meta_client_connections")
    op.drop_index("ix_pitboss_meta_client_connections_ad_account_id", table_name="pitboss_meta_client_connections")
    op.drop_index("ix_pitboss_meta_client_connections_client", table_name="pitboss_meta_client_connections")
    op.drop_index("ix_pitboss_meta_client_connections_status", table_name="pitboss_meta_client_connections")
    op.drop_table("pitboss_meta_client_connections")

