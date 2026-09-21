"""Routine conversation, lịch bền và trigger thủ công riêng occurrence lịch."""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("routines", sa.Column("conversation_id", sa.Text(), nullable=True))
    op.add_column("routines", sa.Column("next_scheduled_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key("fk_routines_org_id_conversation_id_conversations", "routines", "conversations",
                          ["org_id", "conversation_id"], ["org_id", "conversation_id"])
    op.alter_column("routine_occurrences", "scheduled_at", nullable=True)
    op.add_column("routine_occurrences", sa.Column("trigger_kind", sa.Text(), nullable=False, server_default="scheduled"))
    op.add_column("routine_occurrences", sa.Column("routine_version", sa.Integer(), nullable=False, server_default="0"))
    op.create_check_constraint("trigger_kind", "routine_occurrences", "trigger_kind IN ('scheduled', 'manual')")
    op.create_check_constraint("trigger_time", "routine_occurrences", "(trigger_kind = 'scheduled' AND scheduled_at IS NOT NULL) OR (trigger_kind = 'manual' AND scheduled_at IS NULL)")


def downgrade():
    # Không xóa lịch sử manual; chỉ downgrade khi không có manual occurrence.
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM routine_occurrences WHERE trigger_kind='manual') THEN RAISE EXCEPTION 'Manual occurrence history exists; archive explicitly before downgrade'; END IF; END $$")
    op.drop_constraint("ck_routine_occurrences_trigger_time", "routine_occurrences", type_="check")
    op.drop_constraint("ck_routine_occurrences_trigger_kind", "routine_occurrences", type_="check")
    op.drop_column("routine_occurrences", "routine_version")
    op.drop_column("routine_occurrences", "trigger_kind")
    op.alter_column("routine_occurrences", "scheduled_at", nullable=False)
    op.drop_constraint("fk_routines_org_id_conversation_id_conversations", "routines", type_="foreignkey")
    op.drop_column("routines", "next_scheduled_at")
    op.drop_column("routines", "conversation_id")
