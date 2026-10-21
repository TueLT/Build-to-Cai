"""Nguồn của một version định nghĩa Template (Spec 162): `template_defs.source`.

`catalog:<mục danh mục>@<digest nguồn>` khi admin thêm Template từ thư viện của deployment, `bundle:<digest gói>` khi nhập
từ gói (Spec 161); NULL cho version lưu từ màn Template, seed hay trợ lý. Thư viện dùng cột này để biết Template nào của org
chép từ mục danh mục nào và danh mục đã có bản mới hơn chưa. Chỉ thêm cột nullable, không backfill (bảng chỉ thêm dòng,
trigger chặn UPDATE). SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0076"
down_revision = "0075"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE template_defs ADD COLUMN source TEXT")
    op.execute("ALTER TABLE template_defs ADD CONSTRAINT ck_template_defs_source_length "
               "CHECK (source IS NULL OR char_length(source) <= 200)")


def downgrade():
    op.execute("ALTER TABLE template_defs DROP CONSTRAINT ck_template_defs_source_length")
    op.execute("ALTER TABLE template_defs DROP COLUMN source")
