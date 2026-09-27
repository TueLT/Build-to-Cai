"""Tranh luận có điều phối (Spec 019): lưu vòng tranh luận và phân xử của requester.

- `run_debates`: một dòng theo run moderator (câu hỏi, `interaction` đã pin, trạng thái, lý do kết thúc,
  đánh giá đồng thuận theo vòng, bản tổng hợp, phân xử). Orchestrator ghi sau mỗi lượt graph.
- `run_debate_arguments`: lập luận cuối của từng participant theo vòng (kèm citation), ghi một lần, không
  ghi đè; dùng để hiển thị và audit.
- `run_replies.judgment`: phân xử có cấu trúc (`{choice, participant_id}`) của reply cho wait phân xử;
  NULL với reply thường.

Không backfill: run tạo trước migration pin phiên bản graph cũ và bị kết thúc với
`graph_version_retired` (Spec 015 §3). SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE run_replies ADD COLUMN judgment JSONB")
    op.execute(
        """
        CREATE TABLE run_debates (
            run_id TEXT NOT NULL,
            org_id TEXT NOT NULL,
            moderator_id TEXT NOT NULL,
            question TEXT NOT NULL,
            config JSONB NOT NULL,
            status TEXT NOT NULL,
            end_reason TEXT,
            rounds_completed INTEGER DEFAULT 0 NOT NULL,
            assessments JSONB DEFAULT '[]'::jsonb NOT NULL,
            summary JSONB,
            judgments JSONB DEFAULT '[]'::jsonb NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_run_debates PRIMARY KEY (run_id),
            CONSTRAINT ck_run_debates_status CHECK (status IN ('running', 'awaiting_judgment', 'concluded')),
            CONSTRAINT fk_run_debates_org_id_run_id_runs FOREIGN KEY (org_id, run_id) REFERENCES runs (org_id, run_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE run_debate_arguments (
            run_id TEXT NOT NULL,
            round INTEGER NOT NULL,
            participant_id TEXT NOT NULL,
            org_id TEXT NOT NULL,
            child_run_id TEXT,
            status TEXT NOT NULL,
            argument TEXT NOT NULL,
            citations JSONB DEFAULT '[]'::jsonb NOT NULL,
            failure_code TEXT,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_run_debate_arguments PRIMARY KEY (run_id, round, participant_id),
            CONSTRAINT ck_run_debate_arguments_round_positive CHECK (round >= 1),
            CONSTRAINT ck_run_debate_arguments_status CHECK (status IN ('succeeded', 'failed')),
            CONSTRAINT fk_run_debate_arguments_org_id_run_id_runs FOREIGN KEY (org_id, run_id)
                REFERENCES runs (org_id, run_id)
        )
        """
    )


def downgrade():
    op.execute("DROP TABLE run_debate_arguments")
    op.execute("DROP TABLE run_debates")
    op.execute("ALTER TABLE run_replies DROP COLUMN judgment")
