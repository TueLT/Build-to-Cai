"""Ngữ cảnh của việc giao và tin agent giao việc gửi vào luồng (Spec 066).

- `assignments.thread_root_id` (TEXT, NULL): việc đầu của chuỗi việc tiếp nối mà việc này thuộc về (`continue_task`, §2) —
  web gộp chuỗi thành một luồng; NULL = việc không tiếp nối việc nào (kể cả dữ liệu cũ có `reference_assignment_ids` tự
  điền theo Spec 055 Q19: vẫn hiện như trước). Không backfill.
- `runs.guidance_seen_revision` (INTEGER, mặc định 0): số chỉ dẫn (`msg:<run>:guidance:<n>`) run đang chờ con đã thấy hoặc
  đã được đánh thức để xử lý (§3); `guidance_revision` lớn hơn số này khi run `waiting_children` → đánh thức một lượt
  `guidance_waiting`. Dữ liệu cũ đặt bằng `guidance_revision` (chỉ dẫn đã gửi trước migration không đánh thức run nào).

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0064"
down_revision = "0063"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE assignments ADD COLUMN thread_root_id TEXT")
    op.execute("CREATE INDEX ix_assignments_thread_root_id ON assignments (thread_root_id) "
               "WHERE thread_root_id IS NOT NULL")
    op.execute("ALTER TABLE runs ADD COLUMN guidance_seen_revision INTEGER NOT NULL DEFAULT 0")
    op.execute("UPDATE runs SET guidance_seen_revision = guidance_revision WHERE guidance_revision > 0")


def downgrade():
    op.execute("ALTER TABLE runs DROP COLUMN guidance_seen_revision")
    op.execute("DROP INDEX ix_assignments_thread_root_id")
    op.execute("ALTER TABLE assignments DROP COLUMN thread_root_id")
