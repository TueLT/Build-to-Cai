"""Effect gọi tool MCP ghi (Spec 022 §2): trạng thái effect mới và receipt của lời gọi tool.

- `effects.status` nhận thêm `executing` (platform đã ghi trước khi gọi tool) và `unconfirmed` (đã gửi lời gọi mà
  không rõ kết quả: timeout/crash; cần con người đối soát, không gọi lại).
- `receipts`: `task_id`/`notification_id` thành nullable (effect tool không tạo task); thêm `tool_id`, `call_id`,
  `result_status`, `result_digest` (digest kết quả, không lưu nội dung). Check `target`: receipt là của task
  (task + notification) hoặc của tool (đủ bốn cột tool).

Không backfill: receipt cũ đều là effect task. Downgrade xóa receipt tool và đưa effect `executing`/`unconfirmed` về
`failed` để ràng buộc cũ còn đúng. SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

OLD_STATUSES = "('pending', 'waiting_access', 'succeeded', 'failed')"
NEW_STATUSES = "('pending', 'waiting_access', 'succeeded', 'failed', 'executing', 'unconfirmed')"
TOOL_COLUMNS = ("tool_id", "call_id", "result_status", "result_digest")


def upgrade():
    op.execute("ALTER TABLE effects DROP CONSTRAINT ck_effects_status")
    op.execute(f"ALTER TABLE effects ADD CONSTRAINT ck_effects_status CHECK (status IN {NEW_STATUSES})")
    op.execute("ALTER TABLE receipts ALTER COLUMN task_id DROP NOT NULL")
    op.execute("ALTER TABLE receipts ALTER COLUMN notification_id DROP NOT NULL")
    for name in TOOL_COLUMNS:
        op.execute(f"ALTER TABLE receipts ADD COLUMN {name} TEXT")
    op.execute(
        "ALTER TABLE receipts ADD CONSTRAINT ck_receipts_target CHECK ("
        "(task_id IS NOT NULL AND notification_id IS NOT NULL) OR (tool_id IS NOT NULL AND call_id IS NOT NULL"
        " AND result_status IS NOT NULL AND result_digest IS NOT NULL))"
    )


def downgrade():
    op.execute("ALTER TABLE receipts DROP CONSTRAINT ck_receipts_target")
    op.execute("DELETE FROM receipts WHERE task_id IS NULL")
    for name in TOOL_COLUMNS:
        op.execute(f"ALTER TABLE receipts DROP COLUMN {name}")
    op.execute("ALTER TABLE receipts ALTER COLUMN notification_id SET NOT NULL")
    op.execute("ALTER TABLE receipts ALTER COLUMN task_id SET NOT NULL")
    op.execute("UPDATE effects SET status = 'failed' WHERE status IN ('executing', 'unconfirmed')")
    op.execute("ALTER TABLE effects DROP CONSTRAINT ck_effects_status")
    op.execute(f"ALTER TABLE effects ADD CONSTRAINT ck_effects_status CHECK (status IN {OLD_STATUSES})")
