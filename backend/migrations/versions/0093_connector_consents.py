"""Đồng ý cho agent dùng tài khoản riêng (Spec 164): `connector_consents`.

Bảng mới bật policy tenant (Spec 110). Không backfill: người đã kết nối tài khoản riêng được hỏi một lần cho mỗi agent
(Spec 164, quyết định 7). SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

from persistence.rls import disable_org_rls, enable_org_rls

revision = "0093"
down_revision = "0092"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE connector_consents (
            consent_id TEXT NOT NULL,
            org_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            connector_id TEXT NOT NULL,
            agent_id TEXT,
            scope TEXT NOT NULL,
            conversation_id TEXT,
            request_id TEXT,
            expires_at TIMESTAMP WITH TIME ZONE,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_connector_consents PRIMARY KEY (consent_id),
            CONSTRAINT ck_connector_consents_scope CHECK (scope IN ('once', 'always')),
            CONSTRAINT ck_connector_consents_once_has_conversation CHECK (scope <> 'once' OR (conversation_id IS NOT NULL
                AND agent_id IS NOT NULL AND expires_at IS NOT NULL)),
            CONSTRAINT fk_connector_consents_org_id_principal_id_principals FOREIGN KEY (org_id, principal_id)
                REFERENCES principals (org_id, principal_id)
        )
        """
    )
    op.execute("CREATE INDEX ix_connector_consents_org_id_principal_id ON connector_consents (org_id, principal_id)")
    op.execute("CREATE UNIQUE INDEX uq_connector_consents_always ON connector_consents (org_id, principal_id, "
               "connector_id, coalesce(agent_id, '')) WHERE scope = 'always'")
    for statement in enable_org_rls("connector_consents"):
        op.execute(statement)


def downgrade():
    for statement in disable_org_rls("connector_consents"):
        op.execute(statement)
    op.execute("DROP TABLE connector_consents")
