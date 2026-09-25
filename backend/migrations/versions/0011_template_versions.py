"""Template version bất biến theo org và con trỏ version hiện hành (Spec 009 §1, §9).

SQL viết tường minh, không import bảng từ `persistence.schema`, để migration không đổi theo
schema hiện tại. `template_versions` chặn UPDATE/DELETE bằng trigger như 0007/0008.
"""
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE template_versions (
            org_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            template_id TEXT NOT NULL,
            content JSONB NOT NULL,
            digest TEXT NOT NULL,
            created_by TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT pk_template_versions PRIMARY KEY (org_id, version),
            CONSTRAINT ck_template_versions_version_positive CHECK (version >= 1)
        )
        """
    )
    op.execute(
        """CREATE FUNCTION prevent_template_version_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'template_versions is immutable'; END; $$"""
    )
    op.execute(
        "CREATE TRIGGER template_versions_immutable BEFORE UPDATE OR DELETE ON template_versions"
        " FOR EACH ROW EXECUTE FUNCTION prevent_template_version_mutation()"
    )
    op.execute(
        """
        CREATE TABLE template_current (
            org_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT pk_template_current PRIMARY KEY (org_id),
            CONSTRAINT fk_template_current_org_id_version_template_versions
                FOREIGN KEY (org_id, version) REFERENCES template_versions (org_id, version)
        )
        """
    )


def downgrade():
    op.execute("DROP TABLE template_current")
    op.execute("DROP TABLE template_versions")
    op.execute("DROP FUNCTION prevent_template_version_mutation()")
