"""Memory hai kho: chung của agent và riêng của từng người (Spec 063 §3, C6).

- `memory_files.owner_id`, `memory_file_revisions.owner_id` (TEXT NOT NULL, mặc định ''): '' = kho chung của agent
  (`/memories/shared/…`, ai dùng agent cũng thấy); principal_id = kho riêng của người đó (`/memories/user/…`, chỉ người đó
  và agent khi làm việc cho người đó đọc/ghi). Khóa chính thêm `owner_id`.
- Dữ liệu cũ thuộc kho chung: path `/memories/<x>` chuyển thành `/memories/shared/<x>` (cả file và lịch sử revision).

Downgrade: xóa kho riêng của người (không có chỗ trong schema cũ), path `/memories/shared/<x>` trở lại `/memories/<x>`.
SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0062"
down_revision = "0061"
branch_labels = None
depends_on = None

_TABLES = (("memory_files", "org_id, agent_id, owner_id, path", "org_id, agent_id, path"),
           ("memory_file_revisions", "org_id, agent_id, owner_id, path, revision", "org_id, agent_id, path, revision"))


def upgrade():
    for table, key, _ in _TABLES:
        op.execute(f"ALTER TABLE {table} ADD COLUMN owner_id TEXT DEFAULT '' NOT NULL")
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT pk_{table}")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT pk_{table} PRIMARY KEY ({key})")
        op.execute(f"UPDATE {table} SET path = '/memories/shared' || substr(path, length('/memories') + 1) "
                   "WHERE path LIKE '/memories/%'")


def downgrade():
    for table, _, key in _TABLES:
        op.execute(f"DELETE FROM {table} WHERE owner_id <> ''")
        op.execute(f"UPDATE {table} SET path = '/memories' || substr(path, length('/memories/shared') + 1) "
                   "WHERE path LIKE '/memories/shared/%'")
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT pk_{table}")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT pk_{table} PRIMARY KEY ({key})")
        op.execute(f"ALTER TABLE {table} DROP COLUMN owner_id")
