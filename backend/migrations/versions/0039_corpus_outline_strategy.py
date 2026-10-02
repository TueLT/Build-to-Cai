"""Chiến lược corpus `outline` (Spec 053): registry `corpora` nhận thêm giá trị `outline`.

Corpus `outline` không ingest/index (không có chunk); chỉ ràng buộc giá trị `strategy` đổi. Downgrade thất bại nếu còn
corpus `outline` (không tự đổi chiến lược của Template đã seed).

Khi gộp với hạng mục song song cũng thêm migration sau 0038, nối `down_revision` sau migration thực sự đứng trước (có thể
phải đánh số lại). SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE corpora DROP CONSTRAINT ck_corpora_strategy")
    op.execute("ALTER TABLE corpora ADD CONSTRAINT ck_corpora_strategy "
               "CHECK (strategy IN ('full_context', 'indexed', 'outline'))")


def downgrade():
    op.execute("ALTER TABLE corpora DROP CONSTRAINT ck_corpora_strategy")
    op.execute("ALTER TABLE corpora ADD CONSTRAINT ck_corpora_strategy CHECK (strategy IN ('full_context', 'indexed'))")
