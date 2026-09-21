"""Pin cấu hình execution theo run; không backfill run cũ bằng cấu hình mới."""
from alembic import op
from persistence.schema import run_config_snapshots

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    run_config_snapshots.create(op.get_bind(), checkfirst=True)
    op.execute("""CREATE FUNCTION prevent_run_config_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN RAISE EXCEPTION 'run_config_snapshots is immutable'; END; $$""")
    op.execute("CREATE TRIGGER run_config_immutable BEFORE UPDATE OR DELETE ON run_config_snapshots FOR EACH ROW EXECUTE FUNCTION prevent_run_config_mutation()")


def downgrade():
    run_config_snapshots.drop(op.get_bind())
    op.execute("DROP FUNCTION prevent_run_config_mutation()")
