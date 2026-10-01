"""Token vào đọc từ prompt cache (Spec 041 §4): `run_usage.cached_input_tokens`, `run_tree_budgets.cached_input_tokens`.

Chỉ con số (quyết định của Project Lead, Spec 036 §6.1): phần của `input_tokens` provider báo là cached
(`usage.input_tokens_details.cached_tokens`). `input_tokens` giữ nguyên nghĩa (gồm cả phần cache); ngân sách tính
`input − cached + cached × CAI_BUDGET_CACHED_INPUT_WEIGHT + output` lúc đọc. Dòng cũ = 0 (không backfill).

Đánh số 0033 vì 0032 có thể được dùng bởi nhánh sửa finding High của audit; khi gộp, đổi `down_revision` thành "0032"
nếu 0032 vào trước. SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0033"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE run_usage ADD COLUMN cached_input_tokens BIGINT NOT NULL DEFAULT 0")
    op.execute("ALTER TABLE run_tree_budgets ADD COLUMN cached_input_tokens BIGINT NOT NULL DEFAULT 0")


def downgrade():
    op.execute("ALTER TABLE run_tree_budgets DROP COLUMN cached_input_tokens")
    op.execute("ALTER TABLE run_usage DROP COLUMN cached_input_tokens")
