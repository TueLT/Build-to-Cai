"""Hoạt động của người dùng (Spec 166): index cho danh sách theo người và cho việc do routine mở.

- `ix_turn_requests_org_id_requester_id_created_seq`: việc của một người (đang làm, đã xong) mới nhất trước, phân trang
  theo `created_seq`.
- `ix_routine_occurrences_org_id_request_id`: tra routine đã mở một request (dòng "từ lịch chạy").

Không đổi dữ liệu; hai bảng đã có RLS từ 0079. SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0088"
down_revision = "0087"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE INDEX ix_turn_requests_org_id_requester_id_created_seq "
               "ON turn_requests (org_id, requester_id, created_seq)")
    op.execute("CREATE INDEX ix_routine_occurrences_org_id_request_id ON routine_occurrences (org_id, request_id) "
               "WHERE request_id IS NOT NULL")


def downgrade():
    op.execute("DROP INDEX ix_routine_occurrences_org_id_request_id")
    op.execute("DROP INDEX ix_turn_requests_org_id_requester_id_created_seq")
