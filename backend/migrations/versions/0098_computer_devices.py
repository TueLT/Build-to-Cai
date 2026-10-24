"""Máy tính của chính người dùng (Spec 173, ADR 033): máy đã ghép, mã ghép, site được phép, máy chọn cho hội thoại.

- `computer_devices`: máy đã ghép của một người trong org; token máy chỉ lưu sha256 (`token_hash`, unique), địa chỉ
  relay của instance API đang giữ kết nối, hồ sơ chờ xoá khi máy nối lại (`pending_forget`).
- `computer_device_pairings`: mã ghép một lần (sha256), sống 10 phút.
- `computer_device_sites`: site người đã cho phép luôn trên máy đó.
- `computer_device_uses`: máy người chọn cho một hội thoại.
- `computer_sessions`: thêm `device_id` (phiên trên máy người) và `approved_sites` (site cho phép trong phiên). Khóa
  phiên sống tách hai unique index: phiên cloud (`device_id IS NULL`) và phiên trên máy người (thêm `device_id`).

Chỉ thêm bảng/cột, không backfill. Hạ cấp xoá bảng, cột và trả unique index cũ (phiên sống trên máy người bị đóng
trước). SQL tường minh, không import `persistence.schema`. Bảng mới bật row-level security theo org (Spec 110).
"""
from alembic import op

from persistence.rls import disable_org_rls, enable_org_rls

TABLES = ("computer_devices", "computer_device_pairings", "computer_device_sites", "computer_device_uses")
LIVE = "status IN ('starting', 'ready', 'ending')"

revision = "0098"
down_revision = "0093"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE computer_devices (
            device_id TEXT NOT NULL,
            org_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            name TEXT NOT NULL,
            platform TEXT,
            helper_version TEXT,
            token_hash TEXT NOT NULL,
            status TEXT DEFAULT 'active' NOT NULL,
            relay_url TEXT,
            connected_at TIMESTAMP WITH TIME ZONE,
            last_seen_at TIMESTAMP WITH TIME ZONE,
            pending_forget JSONB DEFAULT '[]'::jsonb NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            revoked_at TIMESTAMP WITH TIME ZONE,
            revoked_by TEXT,
            CONSTRAINT pk_computer_devices PRIMARY KEY (device_id),
            CONSTRAINT ck_computer_devices_status CHECK (status IN ('active', 'revoked')),
            CONSTRAINT fk_computer_devices_org_id_principal_id_principals FOREIGN KEY (org_id, principal_id)
                REFERENCES principals (org_id, principal_id),
            CONSTRAINT uq_computer_devices_token_hash UNIQUE (token_hash),
            CONSTRAINT uq_computer_devices_org_id_device_id UNIQUE (org_id, device_id)
        )
        """
    )
    op.execute("CREATE INDEX ix_computer_devices_org_id_principal_id ON computer_devices (org_id, principal_id)")
    op.execute(
        """
        CREATE TABLE computer_device_pairings (
            pairing_id TEXT NOT NULL,
            org_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            code_hash TEXT NOT NULL,
            expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
            used_at TIMESTAMP WITH TIME ZONE,
            device_id TEXT,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_computer_device_pairings PRIMARY KEY (pairing_id),
            CONSTRAINT fk_computer_device_pairings_org_id_principal_id_principals FOREIGN KEY (org_id, principal_id)
                REFERENCES principals (org_id, principal_id),
            CONSTRAINT uq_computer_device_pairings_code_hash UNIQUE (code_hash)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_computer_device_pairings_org_id_principal_id ON computer_device_pairings (org_id, principal_id)
        """
    )
    op.execute(
        """
        CREATE TABLE computer_device_sites (
            org_id TEXT NOT NULL,
            device_id TEXT NOT NULL,
            site TEXT NOT NULL,
            created_by TEXT NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_computer_device_sites PRIMARY KEY (device_id, site),
            CONSTRAINT fk_computer_device_sites_org_id_device_id_computer_devices FOREIGN KEY (org_id, device_id)
                REFERENCES computer_devices (org_id, device_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE computer_device_uses (
            org_id TEXT NOT NULL,
            conversation_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            device_id TEXT NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_computer_device_uses PRIMARY KEY (org_id, conversation_id, principal_id),
            CONSTRAINT fk_computer_device_uses_org_id_conversation_id_conversations FOREIGN KEY (org_id, conversation_id)
                REFERENCES conversations (org_id, conversation_id),
            CONSTRAINT fk_computer_device_uses_org_id_device_id_computer_devices FOREIGN KEY (org_id, device_id)
                REFERENCES computer_devices (org_id, device_id)
        )
        """
    )
    op.execute("CREATE INDEX ix_computer_device_uses_org_id_device_id ON computer_device_uses (org_id, device_id)")
    op.execute("ALTER TABLE computer_sessions ADD COLUMN device_id TEXT")
    op.execute("ALTER TABLE computer_sessions ADD COLUMN approved_sites JSONB DEFAULT '[]'::jsonb NOT NULL")
    op.execute(
        """
        ALTER TABLE computer_sessions ADD CONSTRAINT fk_computer_sessions_org_id_device_id_computer_devices
            FOREIGN KEY (org_id, device_id) REFERENCES computer_devices (org_id, device_id)
        """
    )
    op.execute("DROP INDEX uq_computer_sessions_live_key")
    op.execute(
        f"""
        CREATE UNIQUE INDEX uq_computer_sessions_live_key ON computer_sessions (org_id, agent_id, principal_id, kind)
            WHERE {LIVE} AND device_id IS NULL
        """
    )
    op.execute(
        f"""
        CREATE UNIQUE INDEX uq_computer_sessions_live_device_key
            ON computer_sessions (org_id, agent_id, principal_id, kind, device_id)
            WHERE {LIVE} AND device_id IS NOT NULL
        """
    )
    for table in TABLES:
        for statement in enable_org_rls(table):
            op.execute(statement)


def downgrade():
    for table in reversed(TABLES):
        for statement in disable_org_rls(table):
            op.execute(statement)
    op.execute(
        f"""
        UPDATE computer_sessions SET status = 'ended', ended_at = now(), end_reason = 'downgrade'
            WHERE device_id IS NOT NULL AND {LIVE}
        """
    )
    op.execute("DROP INDEX uq_computer_sessions_live_device_key")
    op.execute("DROP INDEX uq_computer_sessions_live_key")
    op.execute(
        f"""
        CREATE UNIQUE INDEX uq_computer_sessions_live_key ON computer_sessions (org_id, agent_id, principal_id, kind)
            WHERE {LIVE}
        """
    )
    op.execute("ALTER TABLE computer_sessions DROP CONSTRAINT fk_computer_sessions_org_id_device_id_computer_devices")
    op.execute("ALTER TABLE computer_sessions DROP COLUMN approved_sites")
    op.execute("ALTER TABLE computer_sessions DROP COLUMN device_id")
    op.execute("DROP TABLE computer_device_uses")
    op.execute("DROP TABLE computer_device_sites")
    op.execute("DROP TABLE computer_device_pairings")
    op.execute("DROP TABLE computer_devices")
