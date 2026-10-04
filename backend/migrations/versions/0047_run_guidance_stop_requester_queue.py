"""Điều hướng, Dừng, hàng đợi theo requester (Spec 055 §4, slice 2).

- Index "một request active" đổi từ `(org, conversation)` sang `(org, conversation, requester_id)`
  (`uq_turn_requests_one_active_per_requester`): mỗi requester một việc active trong hội thoại/phòng, requester khác chạy
  song song (Q9/Q25). Downgrade dựng lại index cũ — lỗi nếu hội thoại đang có hơn một request active (chờ các request đó
  kết thúc rồi downgrade).
- `runs.guidance_revision`: số chỉ dẫn (`msg:<run>:guidance:<n>`) đã gửi cho riêng run này; graph so với số đã áp trong
  state và đưa chỉ dẫn mới vào context ở lượt model kế tiếp.
- `runs.stop_requested_at`: cờ Dừng của riêng run (và cây con của nó); NULL = không dừng.
- `messages.source_message_id`: tin gốc của chỉ dẫn tạo bằng "Áp dụng" (tin của người khác); NULL với tin khác.

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("DROP INDEX uq_turn_requests_one_active_per_conversation")
    op.execute("CREATE UNIQUE INDEX uq_turn_requests_one_active_per_requester "
               "ON turn_requests (org_id, conversation_id, requester_id) WHERE status = 'active'")
    op.execute("ALTER TABLE runs ADD COLUMN guidance_revision INTEGER NOT NULL DEFAULT 0")
    op.execute("ALTER TABLE runs ADD COLUMN stop_requested_at TIMESTAMPTZ")
    op.execute("ALTER TABLE messages ADD COLUMN source_message_id TEXT")


def downgrade():
    op.execute("ALTER TABLE messages DROP COLUMN source_message_id")
    op.execute("ALTER TABLE runs DROP COLUMN stop_requested_at")
    op.execute("ALTER TABLE runs DROP COLUMN guidance_revision")
    op.execute("DROP INDEX uq_turn_requests_one_active_per_requester")
    op.execute("CREATE UNIQUE INDEX uq_turn_requests_one_active_per_conversation "
               "ON turn_requests (org_id, conversation_id) WHERE status = 'active'")
