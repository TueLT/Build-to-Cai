"""Routine v2 (Spec 165): bốn dạng lịch, Đã xong, webhook.

- `routines.frequency` (`daily` | `hourly` | `monthly` | `once`, mặc định `daily`: routine cũ không đổi), `every_hours`,
  `until_time`, `month_day`, `run_on`, `ends_on`; check mỗi dạng lịch có đúng field của nó.
- `routines.completed_at`: lúc routine thành Đã xong (không còn lần chạy nào).
- `routines.webhook_token_hash` (SHA-256 hex của khóa), `webhook_token_hint` (4 ký tự cuối), `webhook_created_at`: có cả ba
  hoặc không có gì. Khóa thô không bao giờ lưu.
- `routine_occurrences.trigger_kind` thêm `webhook` (không có `scheduled_at`, như `manual`).

Downgrade từ chối khi đã có routine dạng mới hoặc occurrence webhook (mất lịch/lịch sử nếu bỏ cột). SQL tường minh, không
import `persistence.schema`. Hai bảng đã có RLS từ 0079.
"""
from alembic import op

revision = "0087"
down_revision = "0086"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE routines ADD COLUMN frequency TEXT NOT NULL DEFAULT 'daily', "
               "ADD COLUMN every_hours SMALLINT, ADD COLUMN until_time TEXT, ADD COLUMN month_day SMALLINT, "
               "ADD COLUMN run_on DATE, ADD COLUMN ends_on DATE, ADD COLUMN completed_at TIMESTAMP WITH TIME ZONE, "
               "ADD COLUMN webhook_token_hash TEXT, ADD COLUMN webhook_token_hint TEXT, "
               "ADD COLUMN webhook_created_at TIMESTAMP WITH TIME ZONE")
    op.execute("ALTER TABLE routines ADD CONSTRAINT ck_routines_frequency "
               "CHECK (frequency IN ('daily', 'hourly', 'monthly', 'once'))")
    op.execute("ALTER TABLE routines ADD CONSTRAINT ck_routines_hourly_fields "
               "CHECK ((frequency = 'hourly') = (every_hours IS NOT NULL) "
               "AND (every_hours IS NULL OR every_hours BETWEEN 1 AND 12) "
               "AND (until_time IS NULL OR frequency = 'hourly'))")
    op.execute("ALTER TABLE routines ADD CONSTRAINT ck_routines_monthly_fields "
               "CHECK ((frequency = 'monthly') = (month_day IS NOT NULL) "
               "AND (month_day IS NULL OR month_day BETWEEN 1 AND 31))")
    op.execute("ALTER TABLE routines ADD CONSTRAINT ck_routines_once_fields "
               "CHECK ((frequency = 'once') = (run_on IS NOT NULL) AND (ends_on IS NULL OR frequency <> 'once'))")
    op.execute("ALTER TABLE routines ADD CONSTRAINT ck_routines_webhook "
               "CHECK ((webhook_token_hash IS NULL) = (webhook_token_hint IS NULL) "
               "AND (webhook_token_hash IS NULL) = (webhook_created_at IS NULL))")
    op.execute("ALTER TABLE routine_occurrences DROP CONSTRAINT ck_routine_occurrences_trigger_time")
    op.execute("ALTER TABLE routine_occurrences DROP CONSTRAINT ck_routine_occurrences_trigger_kind")
    op.execute("ALTER TABLE routine_occurrences ADD CONSTRAINT ck_routine_occurrences_trigger_kind "
               "CHECK (trigger_kind IN ('scheduled', 'manual', 'webhook'))")
    op.execute("ALTER TABLE routine_occurrences ADD CONSTRAINT ck_routine_occurrences_trigger_time "
               "CHECK ((trigger_kind = 'scheduled' AND scheduled_at IS NOT NULL) "
               "OR (trigger_kind IN ('manual', 'webhook') AND scheduled_at IS NULL))")


def downgrade():
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM routines WHERE frequency <> 'daily' OR position(',' in schedule) > 0) "
               "OR EXISTS (SELECT 1 FROM routine_occurrences WHERE trigger_kind = 'webhook') THEN RAISE EXCEPTION "
               "'Routine Spec 165 (dạng lịch mới hoặc occurrence webhook) tồn tại; lưu trữ rồi mới downgrade'; END IF; END $$")
    op.execute("ALTER TABLE routine_occurrences DROP CONSTRAINT ck_routine_occurrences_trigger_time")
    op.execute("ALTER TABLE routine_occurrences DROP CONSTRAINT ck_routine_occurrences_trigger_kind")
    op.execute("ALTER TABLE routine_occurrences ADD CONSTRAINT ck_routine_occurrences_trigger_kind "
               "CHECK (trigger_kind IN ('scheduled', 'manual'))")
    op.execute("ALTER TABLE routine_occurrences ADD CONSTRAINT ck_routine_occurrences_trigger_time "
               "CHECK ((trigger_kind = 'scheduled' AND scheduled_at IS NOT NULL) "
               "OR (trigger_kind = 'manual' AND scheduled_at IS NULL))")
    for name in ("webhook", "once_fields", "monthly_fields", "hourly_fields", "frequency"):
        op.execute(f"ALTER TABLE routines DROP CONSTRAINT ck_routines_{name}")
    op.execute("ALTER TABLE routines DROP COLUMN webhook_created_at, DROP COLUMN webhook_token_hint, "
               "DROP COLUMN webhook_token_hash, DROP COLUMN completed_at, DROP COLUMN ends_on, DROP COLUMN run_on, "
               "DROP COLUMN month_day, DROP COLUMN until_time, DROP COLUMN every_hours, DROP COLUMN frequency")
