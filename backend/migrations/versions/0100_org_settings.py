"""Thiết lập của tổ chức (Spec 177 §3): `org_settings` (múi giờ, giờ làm việc, ngày làm việc, hạn duyệt) ở org gốc.

Cột NULL hoặc không có dòng = mặc định trong code; không chép giá trị từ env (`CAI_MEETING_*`, `CAI_APPROVAL_TTL_HOURS`).
Bảng mới bật policy tenant (Spec 110). SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

from persistence.rls import disable_org_rls, enable_org_rls

revision = "0100"
down_revision = "0099"
branch_labels = None
depends_on = None

CLOCK = "'^([01][0-9]|2[0-3]):[0-5][0-9]$'"


def upgrade():
    op.execute(
        f"""
        CREATE TABLE org_settings (
            org_id TEXT NOT NULL,
            timezone TEXT,
            workday_start TEXT,
            workday_end TEXT,
            workdays SMALLINT[],
            approval_ttl_hours INTEGER,
            version INTEGER DEFAULT 1 NOT NULL,
            updated_by TEXT NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_org_settings PRIMARY KEY (org_id),
            CONSTRAINT ck_org_settings_workday_start_format CHECK (workday_start ~ {CLOCK}),
            CONSTRAINT ck_org_settings_workday_end_format CHECK (workday_end ~ {CLOCK}),
            CONSTRAINT ck_org_settings_workday_order CHECK (workday_start < workday_end),
            CONSTRAINT ck_org_settings_workdays_range CHECK (
                cardinality(workdays) >= 1 AND workdays <@ ARRAY[1, 2, 3, 4, 5, 6, 7]::smallint[]),
            CONSTRAINT ck_org_settings_approval_ttl_hours_range CHECK (approval_ttl_hours BETWEEN 1 AND 168)
        )
        """
    )
    for statement in enable_org_rls("org_settings"):
        op.execute(statement)


def downgrade():
    for statement in disable_org_rls("org_settings"):
        op.execute(statement)
    op.execute("DROP TABLE org_settings")
