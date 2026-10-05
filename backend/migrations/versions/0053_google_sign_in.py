"""Đăng nhập bằng Google và tìm giờ họp (Spec 057).

- `google_identities`: email Google (lowercase) admin nhập cho từng người + `sub` lưu ở lần đăng nhập đầu; unique toàn cục
  theo email và theo `sub`.
- `user_sessions`: phiên cookie `cai_session` (chỉ HMAC của token), 7 ngày, `revoked_at` khi đăng xuất/gỡ liên kết.
- `google_signin_states`: state/nonce một lần của luồng đăng nhập (chỉ hash, TTL 10 phút).
- `user_preferences.calendar_freebusy_shared`: cho đồng nghiệp xem lúc rảnh/bận (Q14), mặc định bật.

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE google_identities (
            org_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            email TEXT NOT NULL,
            sub TEXT,
            linked_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_by TEXT NOT NULL,
            version INTEGER DEFAULT 1 NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_google_identities PRIMARY KEY (org_id, principal_id),
            CONSTRAINT uq_google_identities_email UNIQUE (email),
            CONSTRAINT uq_google_identities_sub UNIQUE (sub),
            CONSTRAINT ck_google_identities_email_lowercase CHECK (email = lower(email)),
            CONSTRAINT ck_google_identities_version_positive CHECK (version >= 1),
            CONSTRAINT fk_google_identities_org_id_principal_id_principals FOREIGN KEY (org_id, principal_id)
                REFERENCES principals (org_id, principal_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE user_sessions (
            session_id TEXT NOT NULL,
            token_hash TEXT NOT NULL,
            org_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            auth_method TEXT NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
            revoked_at TIMESTAMP WITH TIME ZONE,
            CONSTRAINT pk_user_sessions PRIMARY KEY (session_id),
            CONSTRAINT uq_user_sessions_token_hash UNIQUE (token_hash),
            CONSTRAINT ck_user_sessions_auth_method CHECK (auth_method IN ('google')),
            CONSTRAINT fk_user_sessions_org_id_principal_id_principals FOREIGN KEY (org_id, principal_id)
                REFERENCES principals (org_id, principal_id)
        )
        """
    )
    op.execute("CREATE INDEX ix_user_sessions_org_id_principal_id ON user_sessions (org_id, principal_id)")
    op.execute(
        """
        CREATE TABLE google_signin_states (
            state_hash TEXT NOT NULL,
            nonce_hash TEXT NOT NULL,
            next_path TEXT NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
            consumed_at TIMESTAMP WITH TIME ZONE,
            CONSTRAINT pk_google_signin_states PRIMARY KEY (state_hash)
        )
        """
    )
    op.execute("ALTER TABLE user_preferences ADD COLUMN calendar_freebusy_shared BOOLEAN DEFAULT true NOT NULL")


def downgrade():
    op.execute("ALTER TABLE user_preferences DROP COLUMN calendar_freebusy_shared")
    op.execute("DROP TABLE google_signin_states")
    op.execute("DROP TABLE user_sessions")
    op.execute("DROP TABLE google_identities")
