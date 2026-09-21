"""Config agent effective và lịch sử lưu trực tiếp từ FE."""
from alembic import op
from persistence.schema import agent_config_bundles, agent_config_revisions

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    agent_config_bundles.create(op.get_bind())
    agent_config_revisions.create(op.get_bind())
    op.execute("CREATE TRIGGER config_revision_immutable BEFORE UPDATE OR DELETE ON agent_config_revisions FOR EACH ROW EXECUTE FUNCTION prevent_run_config_mutation()")


def downgrade():
    agent_config_revisions.drop(op.get_bind())
    agent_config_bundles.drop(op.get_bind())
