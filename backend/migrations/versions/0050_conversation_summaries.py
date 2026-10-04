"""Ngân sách history và tóm tắt hội thoại (Spec 055 §7, slice 5).

- `org_model_settings.compaction_soft_pct` / `compaction_hard_pct` (mặc định 50 / 75, 0 < mềm < cứng ≤ 100): ngưỡng tóm
  tắt theo % cửa sổ context của model trên tổng input của lượt.
- `run_usage.first_input_tokens`: token vào provider báo cho lời gọi model đầu tiên của run (ước lượng phần cố định).
- `conversation_summaries`: bản tóm tắt các lượt cũ theo (hội thoại, agent đích), append-only theo `version`.
- `conversation_summary_jobs`: hàng đợi tóm tắt nền, một job mỗi (hội thoại, agent đích).

SQL tường minh, không import `persistence.schema`. Nối sau 0049 (chuỗi 0046 → 0050 của Spec 055).
"""
from alembic import op

revision = "0050"
down_revision = "0049"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE org_model_settings ADD COLUMN compaction_soft_pct INTEGER NOT NULL DEFAULT 50")
    op.execute("ALTER TABLE org_model_settings ADD COLUMN compaction_hard_pct INTEGER NOT NULL DEFAULT 75")
    op.execute(
        "ALTER TABLE org_model_settings ADD CONSTRAINT ck_org_model_settings_compaction_thresholds CHECK "
        "(compaction_soft_pct > 0 AND compaction_soft_pct < compaction_hard_pct AND compaction_hard_pct <= 100)"
    )
    op.execute("ALTER TABLE run_usage ADD COLUMN first_input_tokens BIGINT")
    op.execute(
        """
        CREATE TABLE conversation_summaries (
            org_id TEXT NOT NULL,
            conversation_id TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            covers_through_sequence BIGINT NOT NULL,
            turns_covered INTEGER NOT NULL,
            lines JSONB NOT NULL,
            model TEXT NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_conversation_summaries PRIMARY KEY (org_id, conversation_id, agent_id, version),
            CONSTRAINT ck_conversation_summaries_version_positive CHECK (version >= 1),
            CONSTRAINT ck_conversation_summaries_turns_covered_positive CHECK (turns_covered >= 1),
            CONSTRAINT fk_conversation_summaries_conversation FOREIGN KEY (org_id, conversation_id)
                REFERENCES conversations (org_id, conversation_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE conversation_summary_jobs (
            org_id TEXT NOT NULL,
            conversation_id TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            status TEXT DEFAULT 'queued' NOT NULL,
            attempts INTEGER DEFAULT 0 NOT NULL,
            next_attempt_at TIMESTAMP WITH TIME ZONE,
            lease_expires_at TIMESTAMP WITH TIME ZONE,
            failure_code TEXT,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_conversation_summary_jobs PRIMARY KEY (org_id, conversation_id, agent_id),
            CONSTRAINT ck_conversation_summary_jobs_status CHECK (status IN ('queued', 'running', 'failed')),
            CONSTRAINT fk_conversation_summary_jobs_conversation FOREIGN KEY (org_id, conversation_id)
                REFERENCES conversations (org_id, conversation_id)
        )
        """
    )


def downgrade():
    op.execute("DROP TABLE conversation_summary_jobs")
    op.execute("DROP TABLE conversation_summaries")
    op.execute("ALTER TABLE run_usage DROP COLUMN first_input_tokens")
    op.execute("ALTER TABLE org_model_settings DROP CONSTRAINT ck_org_model_settings_compaction_thresholds")
    op.execute("ALTER TABLE org_model_settings DROP COLUMN compaction_hard_pct")
    op.execute("ALTER TABLE org_model_settings DROP COLUMN compaction_soft_pct")
