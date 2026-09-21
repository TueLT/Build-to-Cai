"""Audit metadata authorization/approval/effect, không chứa nội dung business."""
from alembic import op
from persistence.schema import audit_events

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    audit_events.create(op.get_bind(), checkfirst=True)
    op.execute("""CREATE FUNCTION prevent_audit_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN RAISE EXCEPTION 'audit_events is append-only'; END; $$""")
    op.execute("CREATE TRIGGER audit_events_append_only BEFORE UPDATE OR DELETE ON audit_events FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation()")


def downgrade():
    audit_events.drop(op.get_bind())
    op.execute("DROP FUNCTION prevent_audit_mutation()")
