"""Một người hoặc agent có danh tính ở nhiều org (Spec 087 §7, giai đoạn 2).

Khóa chính `principals` đổi từ `principal_id` sang `(principal_id, org_id)`: cùng một id có một dòng ở mỗi org (người ở
org cha và space của mình; agent cùng id ở các space dựng từ một Template). Mọi khóa ngoại vào `principals` đã là
`(org_id, principal_id)` qua `uq_principals_org_id_principal_id`, nên giữ ràng buộc unique đó (index theo org) và khóa
chính mới (index theo người) không đụng tới khóa ngoại nào. Dữ liệu không đổi.

Hạ cấp trả khóa chính về `principal_id` khi mỗi id chỉ ở một org; đã có id ở nhiều org thì giữ khóa ghép (không xóa
dữ liệu) và báo ra log; khi đó đọc vẫn đúng nhưng các lệnh ghi `ON CONFLICT (principal_id)` của code trước 0073 sẽ lỗi.

Số 0073, nối sau 0072 (câu hỏi trắc nghiệm, Spec 086). SQL tường minh, không import `persistence.schema`.
"""
import logging

from alembic import op
from sqlalchemy import text

revision = "0073"
down_revision = "0072"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE principals DROP CONSTRAINT pk_principals")
    op.execute("ALTER TABLE principals ADD CONSTRAINT pk_principals PRIMARY KEY (principal_id, org_id)")


def downgrade():
    shared = op.get_bind().execute(text(
        "SELECT principal_id FROM principals GROUP BY principal_id HAVING count(*) > 1 ORDER BY principal_id LIMIT 5"
    )).scalars().all()
    if shared:
        logging.getLogger("alembic.runtime.migration").warning(
            "0073 hạ cấp: giữ khóa chính (principal_id, org_id) vì principal ở nhiều org: %s", ", ".join(shared))
        return
    op.execute("ALTER TABLE principals DROP CONSTRAINT pk_principals")
    op.execute("ALTER TABLE principals ADD CONSTRAINT pk_principals PRIMARY KEY (principal_id)")
