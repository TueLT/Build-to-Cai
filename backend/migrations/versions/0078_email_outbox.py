"""Outbox email (Spec 102 §4): bảng `email_outbox`.

Email ghi vào bảng trong cùng transaction với thay đổi nghiệp vụ (lời mời, thông báo...), worker gửi sau và thử lại theo
lịch. `dedupe_key` (tùy chọn, duy nhất theo org) chặn gửi trùng khi caller chạy lại. Thân email bị xóa khi đã gửi/bỏ qua;
dòng xong việc bị xóa sau 30 ngày. SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0078"
down_revision = "0077"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE email_outbox (
            email_id TEXT NOT NULL,
            org_id TEXT NOT NULL,
            principal_id TEXT,
            template TEXT NOT NULL,
            locale TEXT NOT NULL,
            to_address TEXT NOT NULL,
            subject TEXT NOT NULL,
            body_text TEXT,
            body_html TEXT,
            dedupe_key TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            locked_until TIMESTAMPTZ,
            last_error TEXT,
            provider_message_id TEXT,
            finished_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT pk_email_outbox PRIMARY KEY (email_id),
            CONSTRAINT ck_email_outbox_status CHECK (status IN ('pending', 'sent', 'dead', 'skipped')),
            CONSTRAINT ck_email_outbox_locale CHECK (locale IN ('vi', 'en')),
            CONSTRAINT ck_email_outbox_attempts CHECK (attempts >= 0),
            CONSTRAINT uq_email_outbox_org_id_dedupe_key UNIQUE (org_id, dedupe_key)
        )
    """)
    op.execute("CREATE INDEX ix_email_outbox_due ON email_outbox (next_attempt_at) WHERE status = 'pending'")
    op.execute("CREATE INDEX ix_email_outbox_finished ON email_outbox (status, finished_at) WHERE status <> 'pending'")
    op.execute("CREATE INDEX ix_email_outbox_org_id_created_at ON email_outbox (org_id, created_at)")


def downgrade():
    op.execute("DROP TABLE email_outbox")
