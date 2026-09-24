"""Member profile chung cho người/agent và role membership theo version Template (Spec 009 §2, §9).

Chỉ gồm phần member của 0012 trong spec; `assignments.assignee_kind`, `tasks.source_run_id`,
`effects.effect_type` và `corpora` thuộc phase runtime sau. Khóa ngoại kèm org_id tới
`principals` để DB từ chối liên kết khác org. SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE member_profiles (
            org_id TEXT NOT NULL,
            template_version INTEGER NOT NULL,
            principal_id TEXT NOT NULL,
            position TEXT NOT NULL,
            responsibilities TEXT NOT NULL DEFAULT '',
            reports_to_principal_id TEXT,
            supervisor_principal_id TEXT,
            availability TEXT NOT NULL DEFAULT 'available',
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT pk_member_profiles PRIMARY KEY (org_id, template_version, principal_id),
            CONSTRAINT ck_member_profiles_availability CHECK (availability IN ('available', 'unavailable')),
            CONSTRAINT fk_member_profiles_org_id_template_version_template_versions
                FOREIGN KEY (org_id, template_version) REFERENCES template_versions (org_id, version),
            CONSTRAINT fk_member_profiles_org_id_principal_id_principals
                FOREIGN KEY (org_id, principal_id) REFERENCES principals (org_id, principal_id),
            CONSTRAINT fk_member_profiles_org_id_reports_to_principal_id_principals
                FOREIGN KEY (org_id, reports_to_principal_id) REFERENCES principals (org_id, principal_id),
            CONSTRAINT fk_member_profiles_org_id_supervisor_principal_id_principals
                FOREIGN KEY (org_id, supervisor_principal_id) REFERENCES principals (org_id, principal_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE role_memberships (
            org_id TEXT NOT NULL,
            template_version INTEGER NOT NULL,
            principal_id TEXT NOT NULL,
            role_id TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT pk_role_memberships PRIMARY KEY (org_id, template_version, principal_id, role_id),
            CONSTRAINT fk_role_memberships_org_id_template_version_template_versions
                FOREIGN KEY (org_id, template_version) REFERENCES template_versions (org_id, version),
            CONSTRAINT fk_role_memberships_org_id_principal_id_principals
                FOREIGN KEY (org_id, principal_id) REFERENCES principals (org_id, principal_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_role_memberships_org_id_template_version_role_id"
        " ON role_memberships (org_id, template_version, role_id)"
    )


def downgrade():
    op.execute("DROP TABLE role_memberships")
    op.execute("DROP TABLE member_profiles")
