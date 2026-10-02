"""Fencing token của lượt xử lý request (Spec 044, finding A-2 của audit harness 01/10/2026).

`turn_requests.fencing_token`: số tăng đơn điệu, `claim_next`/`begin_pass` tăng 1 cho mỗi lượt và không bao giờ đặt lại
(khác `attempts`, vốn về 0 khi lượt tới điểm ổn định nên lượt cũ và lượt mới có thể cùng số — ABA). Mọi thao tác lease
và mọi lần ghi trạng thái trong lượt đối chiếu token này (Kleppmann, "How to do distributed locking").

Số 0038: 0037 dành cho hạng mục song song (pause & redirect); khi gộp, nối `down_revision` sau migration thực sự đứng
trước (có thể phải đánh số lại). SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE turn_requests ADD COLUMN fencing_token BIGINT NOT NULL DEFAULT 0")


def downgrade():
    op.execute("ALTER TABLE turn_requests DROP COLUMN fencing_token")
