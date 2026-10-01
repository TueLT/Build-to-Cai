"""Trao đổi giữa agent (Spec 037): `messages.thread_id`.

Một trao đổi giữa agent (agent thread) là một assignment giao cho agent (`assignments.assignee_kind = 'agent'`), suy ra
lúc đọc; không có bảng riêng. Cột mới chỉ quyết định CHỖ HIỂN THỊ của message: `thread_id` = `assignment_id` của trao
đổi mà message chỉ hiện trong đó (kết quả cuối của run con), NULL = hiện trong hội thoại chính như trước. Message vẫn
thuộc hội thoại của người (cùng `conversation_id`, cùng dãy `sequence`); history của model lọc `thread_id IS NULL` nên
message của trao đổi không bao giờ vào model (Spec 037 §3).

Backfill: kết quả cuối của run con đã có (`msg:<run>:final` của run có `parent_run_id`) được gắn vào trao đổi của nó,
nên hội thoại cũ cũng chỉ còn câu hỏi/duyệt của agent con. Không FK tới `assignments` (bảng đó không có unique
`(org_id, assignment_id)`; `child_run_id` cũng không FK), service kiểm cùng org khi đọc.

Đánh số 0031 vì Spec 036 dùng 0030 (`0030_run_budgets`) trên nhánh khác: khi gộp, đổi `down_revision` thành "0030".
SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE messages ADD COLUMN thread_id TEXT")
    op.execute(
        "CREATE INDEX ix_messages_org_id_thread_id ON messages (org_id, thread_id) WHERE thread_id IS NOT NULL"
    )
    op.execute(
        """
        UPDATE messages AS m SET thread_id = a.assignment_id
        FROM assignments AS a, runs AS r
        WHERE a.org_id = m.org_id AND a.child_run_id = m.run_id
          AND r.org_id = m.org_id AND r.run_id = m.run_id AND r.parent_run_id IS NOT NULL
          AND m.message_id = 'msg:' || m.run_id || ':' || 'final'  -- tách ':' để text() không coi là bind param
        """
    )


def downgrade():
    op.execute("DROP INDEX ix_messages_org_id_thread_id")
    op.execute("ALTER TABLE messages DROP COLUMN thread_id")
