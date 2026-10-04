"""Memory bền của agent (F16): thu hẹp về **một file duy nhất** mỗi agent.

Quyết định thiết kế mới: mỗi agent có đúng một file memory `/memories/MEMORY.md`, tự tạo lúc chạy
(`MemoryService.ensure_memory`) — không còn kho file ảo nhiều file. Bảng giữ nguyên schema (khóa cũ
(org, agent, path) vẫn phục vụ revision citable), chỉ dọn dữ liệu:

- Xóa mọi file khác `/memories/MEMORY.md` (kèm revisions) — dữ liệu demo của kho ảo cũ.
- Không backfill stub: file được tạo lazily ở lần chạy/mở đầu tiên.

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None

_MEMORY_PATH = "/memories/MEMORY.md"


def upgrade():
    op.execute(
        f"""
        DELETE FROM memory_file_revisions
        WHERE path <> '{_MEMORY_PATH}'
        """
    )
    op.execute(
        f"""
        DELETE FROM memory_files
        WHERE path <> '{_MEMORY_PATH}'
        """
    )


def downgrade():
    # Không khôi phục được nội dung đã dọn (dữ liệu demo của kho ảo cũ); downgrade chỉ là no-op có chủ đích.
    pass
