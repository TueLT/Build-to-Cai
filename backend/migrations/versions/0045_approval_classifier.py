"""Bộ duyệt tự động (Spec 054 slice 3, ADR 014).

- `proposals.auto_review` (JSONB, NULL = proposal không qua bộ duyệt): kết luận của bộ duyệt tự động cho revision này —
  `verdict` (`approve` | `block` | `none` | `limit`), `reason`, `model`. Ngoài digest; chỉ để hiển thị và đối soát.
- `decisions.on_behalf_of` (TEXT, NULL = con người tự quyết): decision do bộ duyệt tự động ghi thay requester này
  (`actor_id` là bộ duyệt).
- `turn_requests.auto_review_blocks` / `auto_review_consecutive_blocks`: số lần bộ duyệt chặn trong request (tổng / liên
  tiếp) để áp ngưỡng 20 / 3 (ADR 014 §5).

SQL tường minh, không import `persistence.schema`. Decision append-only: thêm cột không đụng trigger chặn UPDATE/DELETE.
"""
from alembic import op

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE proposals ADD COLUMN auto_review JSONB")
    op.execute("ALTER TABLE decisions ADD COLUMN on_behalf_of TEXT")
    op.execute("ALTER TABLE turn_requests ADD COLUMN auto_review_blocks INTEGER NOT NULL DEFAULT 0")
    op.execute("ALTER TABLE turn_requests ADD COLUMN auto_review_consecutive_blocks INTEGER NOT NULL DEFAULT 0")


def downgrade():
    op.execute("ALTER TABLE turn_requests DROP COLUMN auto_review_consecutive_blocks")
    op.execute("ALTER TABLE turn_requests DROP COLUMN auto_review_blocks")
    op.execute("ALTER TABLE decisions DROP COLUMN on_behalf_of")
    op.execute("ALTER TABLE proposals DROP COLUMN auto_review")
