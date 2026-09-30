"""Liên kết định danh ngoài và code liên kết một lần (ADR 012, Spec 027).

- `channel_identities`: binding (channel, external_id) ↔ (org_id, principal_id). Unique
  (channel, external_id) **toàn cục** — một tài khoản Telegram chỉ liên kết được một account = một
  org (ADR 012 D9); unique (org_id, principal_id, channel) — mỗi principal một liên kết mỗi kênh.
  Không lưu token: chỉ ID định danh, bot token nằm ở env của gateway process.
- `identity_link_codes`: code một lần, TTL ngắn; chỉ lưu SHA-256 hash, không lưu code gốc.

Không backfill. SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE channel_identities (
            channel TEXT NOT NULL,
            external_id TEXT NOT NULL,
            org_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            display_name TEXT NOT NULL DEFAULT '',
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT pk_channel_identities PRIMARY KEY (channel, external_id),
            CONSTRAINT ck_channel_identities_channel CHECK (channel IN ('telegram')),
            CONSTRAINT uq_channel_identities_org_id_principal_id_channel
                UNIQUE (org_id, principal_id, channel),
            CONSTRAINT fk_channel_identities_org_id_principal_id_principals
                FOREIGN KEY (org_id, principal_id) REFERENCES principals (org_id, principal_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_channel_identities_org_id_principal_id"
        " ON channel_identities (org_id, principal_id)"
    )
    op.execute(
        """
        CREATE TABLE identity_link_codes (
            code_hash TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            expires_at TIMESTAMPTZ NOT NULL,
            consumed_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT fk_identity_link_codes_org_id_principal_id_principals
                FOREIGN KEY (org_id, principal_id) REFERENCES principals (org_id, principal_id)
        )
        """
    )


def downgrade():
    op.execute("DROP TABLE identity_link_codes")
    op.execute("DROP TABLE channel_identities")
