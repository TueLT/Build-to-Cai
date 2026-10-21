"""Khóa API riêng của org (BYOK, Spec 121): bảng `org_provider_keys`.

Một dòng cho mỗi (org gốc, provider): khóa mã hóa phong bì (bản mã + data key đã bọc + id khóa chủ), 4 ký tự cuối và
vân tay để hiển thị, trạng thái và lần kiểm gần nhất. Không lưu khóa rõ. Xóa org xóa luôn khóa. Policy tenant (Spec 110):
chỉ đọc/ghi trong cây tenant của phạm vi hiện hành. SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

from persistence.rls import disable_org_rls, enable_org_rls

revision = "0080"
down_revision = "0079"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE org_provider_keys (
            org_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            ciphertext BYTEA NOT NULL,
            wrapped_key BYTEA NOT NULL,
            kms_key_id TEXT NOT NULL,
            key_last4 TEXT NOT NULL,
            key_fingerprint TEXT NOT NULL,
            status TEXT NOT NULL,
            validated_at TIMESTAMPTZ NOT NULL,
            last_error TEXT,
            updated_by TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT pk_org_provider_keys PRIMARY KEY (org_id, provider),
            CONSTRAINT ck_org_provider_keys_provider CHECK (provider IN ('openai', 'anthropic')),
            CONSTRAINT ck_org_provider_keys_status CHECK (status IN ('active', 'invalid')),
            CONSTRAINT fk_org_provider_keys_org_id_orgs FOREIGN KEY (org_id) REFERENCES orgs (org_id) ON DELETE CASCADE
        )
    """)
    for statement in enable_org_rls("org_provider_keys"):
        op.execute(statement)


def downgrade():
    for statement in disable_org_rls("org_provider_keys"):
        op.execute(statement)
    op.execute("DROP TABLE org_provider_keys")
