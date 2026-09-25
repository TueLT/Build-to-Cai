"""Metadata của audit `tool_call` (Spec 012 §4.8, addendum P-A8).

Mỗi lần gọi tool connector qua gate ghi một dòng `audit_events` (`event = tool_call`); bốn cột mới,
đều nullable vì các event khác không dùng:

- `call_id`: ID lần gọi (trùng phần cuối `source_id` của evidence `mcp:<tool_id>:<call_id>`);
- `connector`: loại connector (`mcp`);
- `target_origin`: origin server đã pin (`scheme://host[:port]`), không path/query/credential;
- `duration_ms`: thời lượng qua gate.

Không có cột cho nội dung trả về hay credential. `IF NOT EXISTS` vì migration 0006 dựng bảng từ
`persistence.schema` hiện hành. SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

COLUMNS = (("call_id", "TEXT"), ("connector", "TEXT"), ("target_origin", "TEXT"), ("duration_ms", "INTEGER"))


def upgrade():
    for name, kind in COLUMNS:
        op.execute(f"ALTER TABLE audit_events ADD COLUMN IF NOT EXISTS {name} {kind}")


def downgrade():
    for name, _ in COLUMNS:
        op.execute(f"ALTER TABLE audit_events DROP COLUMN IF EXISTS {name}")
