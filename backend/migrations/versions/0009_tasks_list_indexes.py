"""Index phục vụ list task lọc membership kèm cursor ngay trong SQL (F03, ADR 007)."""
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

_REQUESTER_INDEX = "ix_tasks_org_id_requester_id_created_at_task_id"
_ASSIGNEE_INDEX = "ix_tasks_org_id_assignee_ref_created_at_task_id"


def upgrade():
    op.create_index(_ASSIGNEE_INDEX, "tasks", ["org_id", "assignee_ref", "created_at", "task_id"])
    op.create_index(_REQUESTER_INDEX, "tasks", ["org_id", "requester_id", "created_at", "task_id"])


def downgrade():
    op.drop_index(_REQUESTER_INDEX, table_name="tasks")
    op.drop_index(_ASSIGNEE_INDEX, table_name="tasks")
