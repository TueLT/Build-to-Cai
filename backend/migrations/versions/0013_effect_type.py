"""Effect tổng quát (Spec 009 §5, §9): `effects.effect_type` và ứng viên người nhận của proposal.

- `effects.effect_type`: loại effect trong catalog của Template (hoặc alias legacy). Row cũ
  backfill từ `proposals.action` của đúng proposal/revision; cột nullable vì `proposal_id`
  của `effects` nullable từ 0001.
- `proposals.recipient_candidates`: ứng viên platform giải từ role lúc đề xuất (§4); nằm
  ngoài content_digest nên không đổi binding của proposal cũ.

Giữ nguyên `effects.handoff_id` và giá trị status (S6). SQL tường minh, không import
`persistence.schema`.
"""
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE effects ADD COLUMN effect_type TEXT")
    op.execute(
        """
        UPDATE effects SET effect_type = proposals.action
        FROM proposals
        WHERE proposals.proposal_id = effects.proposal_id
          AND proposals.revision = effects.proposal_revision
          AND proposals.org_id = effects.org_id
        """
    )
    op.execute("ALTER TABLE proposals ADD COLUMN recipient_candidates JSONB NOT NULL DEFAULT '[]'::jsonb")


def downgrade():
    op.execute("ALTER TABLE proposals DROP COLUMN recipient_candidates")
    op.execute("ALTER TABLE effects DROP COLUMN effect_type")
