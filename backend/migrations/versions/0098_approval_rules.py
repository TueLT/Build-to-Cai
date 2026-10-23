"""Duyệt v2 (Spec 167): `approval_rules` (quy tắc Hỏi trước / Tự cho phép của thành viên hoặc tổ chức) và
`org_approval_settings` (thành viên được thêm quy tắc Tự cho phép).

Hai bảng mới bật policy tenant (Spec 110). Không backfill. SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

from persistence.rls import disable_org_rls, enable_org_rls

revision = "0098"
down_revision = "0096"
branch_labels = None
depends_on = None

TABLES = ("approval_rules", "org_approval_settings")


def upgrade():
    op.execute(
        """
        CREATE TABLE approval_rules (
            rule_id TEXT NOT NULL,
            org_id TEXT NOT NULL,
            owner_id TEXT,
            behavior TEXT NOT NULL,
            text TEXT NOT NULL,
            agent_id TEXT,
            action TEXT,
            connector_id TEXT,
            origin TEXT NOT NULL,
            created_by TEXT NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            version INTEGER DEFAULT 1 NOT NULL,
            CONSTRAINT pk_approval_rules PRIMARY KEY (rule_id),
            CONSTRAINT ck_approval_rules_behavior CHECK (behavior IN ('ask_first', 'allow_auto')),
            CONSTRAINT ck_approval_rules_origin CHECK (origin IN ('settings', 'card', 'app_level')),
            CONSTRAINT ck_approval_rules_text_length CHECK (char_length(text) BETWEEN 1 AND 300),
            CONSTRAINT ck_approval_rules_app_level_has_connector CHECK (origin <> 'app_level' OR connector_id IS NOT NULL),
            CONSTRAINT fk_approval_rules_org_id_owner_id_principals FOREIGN KEY (org_id, owner_id)
                REFERENCES principals (org_id, principal_id)
        )
        """
    )
    op.execute("CREATE INDEX ix_approval_rules_org_id_owner_id ON approval_rules (org_id, owner_id)")
    op.execute("CREATE UNIQUE INDEX uq_approval_rules_app_level ON approval_rules (org_id, coalesce(owner_id, ''), "
               "connector_id) WHERE origin = 'app_level'")
    op.execute(
        """
        CREATE TABLE org_approval_settings (
            org_id TEXT NOT NULL,
            members_can_allow BOOLEAN DEFAULT true NOT NULL,
            version INTEGER DEFAULT 1 NOT NULL,
            updated_by TEXT NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_org_approval_settings PRIMARY KEY (org_id)
        )
        """
    )
    for table in TABLES:
        for statement in enable_org_rls(table):
            op.execute(statement)


def downgrade():
    for table in reversed(TABLES):
        for statement in disable_org_rls(table):
            op.execute(statement)
        op.execute(f"DROP TABLE {table}")
