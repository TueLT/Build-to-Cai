"""Phòng nhiều người (Spec 055 slice 4, §1 và §6).

- `conversations.kind` (`direct` | `room`, mặc định `direct`) và `conversations.room_id` (NULL với `direct`; với `room` là
  `id` phòng trong `rooms.yaml`). Mỗi (org, room_id) tối đa một hội thoại phòng (index unique một phần).
- `messages.visibility` (`room` | `private`, mặc định `room`): câu trả lời trích nguồn mà có thành viên phòng không đọc
  được → `private` (chỉ requester thấy tới khi chia sẻ). Tin cũ giữ `room`.
- `runs.wait_addressee` (NULL = chờ requester như trước): người được hỏi của wait `input` do `ask_member` mở; route trả
  lời nhận người này hoặc requester.

SQL tường minh, không import `persistence.schema`. Nối sau 0048 (chuỗi 0046 → 0050 của Spec 055).
"""
from alembic import op

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE conversations ADD COLUMN kind TEXT NOT NULL DEFAULT 'direct'")
    op.execute("ALTER TABLE conversations ADD COLUMN room_id TEXT")
    op.execute("ALTER TABLE conversations ADD CONSTRAINT ck_conversations_kind CHECK (kind IN ('direct', 'room'))")
    op.execute("ALTER TABLE conversations ADD CONSTRAINT ck_conversations_room_id_by_kind "
               "CHECK ((kind = 'room') = (room_id IS NOT NULL))")
    op.execute("CREATE UNIQUE INDEX uq_conversations_org_id_room_id ON conversations (org_id, room_id) "
               "WHERE kind = 'room'")
    op.execute("ALTER TABLE messages ADD COLUMN visibility TEXT NOT NULL DEFAULT 'room'")
    op.execute("ALTER TABLE messages ADD CONSTRAINT ck_messages_visibility CHECK (visibility IN ('room', 'private'))")
    op.execute("ALTER TABLE runs ADD COLUMN wait_addressee TEXT")


def downgrade():
    op.execute("ALTER TABLE runs DROP COLUMN wait_addressee")
    op.execute("ALTER TABLE messages DROP CONSTRAINT ck_messages_visibility")
    op.execute("ALTER TABLE messages DROP COLUMN visibility")
    op.execute("DROP INDEX uq_conversations_org_id_room_id")
    op.execute("ALTER TABLE conversations DROP CONSTRAINT ck_conversations_room_id_by_kind")
    op.execute("ALTER TABLE conversations DROP CONSTRAINT ck_conversations_kind")
    op.execute("ALTER TABLE conversations DROP COLUMN room_id")
    op.execute("ALTER TABLE conversations DROP COLUMN kind")
