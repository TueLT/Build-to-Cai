"""Sổ usage và chi phí model (Spec 122): `model_usage_hourly`, `org_usage_caps`, chi phí trên `run_usage`.

`model_usage_hourly`: tổng theo giờ UTC của mọi lời gọi provider (org, provider, model, ai trả tiền, mục đích), chi phí
micro-USD theo bảng giá lúc ghi; `billing_org_id` (org gốc) để cộng hạn mức tháng. `org_usage_caps`: hạn mức owner đặt
cho từng org gốc. Cả hai bảng bật policy tenant (Spec 110). SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

from persistence.rls import disable_org_rls, enable_org_rls

revision = "0086"
down_revision = "0084"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE model_usage_hourly (
            org_id TEXT NOT NULL,
            hour TIMESTAMPTZ NOT NULL,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            billing TEXT NOT NULL,
            purpose TEXT NOT NULL,
            billing_org_id TEXT NOT NULL,
            calls INTEGER NOT NULL DEFAULT 0,
            unpriced_calls INTEGER NOT NULL DEFAULT 0,
            input_tokens BIGINT NOT NULL DEFAULT 0,
            cached_input_tokens BIGINT NOT NULL DEFAULT 0,
            cache_write_tokens BIGINT NOT NULL DEFAULT 0,
            output_tokens BIGINT NOT NULL DEFAULT 0,
            cost_micros BIGINT NOT NULL DEFAULT 0,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT pk_model_usage_hourly PRIMARY KEY (org_id, hour, provider, model, billing, purpose),
            CONSTRAINT ck_model_usage_hourly_billing CHECK (billing IN ('platform', 'byok'))
        )
    """)
    op.execute("CREATE INDEX ix_model_usage_hourly_billing_org_hour ON model_usage_hourly (billing_org_id, hour)")
    op.execute("""
        CREATE TABLE org_usage_caps (
            org_id TEXT NOT NULL,
            monthly_cap_micros BIGINT,
            unlimited BOOLEAN NOT NULL DEFAULT false,
            updated_by TEXT NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT pk_org_usage_caps PRIMARY KEY (org_id),
            CONSTRAINT ck_org_usage_caps_cap
                CHECK (unlimited OR (monthly_cap_micros IS NOT NULL AND monthly_cap_micros >= 0)),
            CONSTRAINT fk_org_usage_caps_org_id_orgs FOREIGN KEY (org_id) REFERENCES orgs (org_id) ON DELETE CASCADE
        )
    """)
    op.execute("ALTER TABLE run_usage ADD COLUMN cost_micros BIGINT NOT NULL DEFAULT 0")
    op.execute("ALTER TABLE run_usage ADD COLUMN platform_cost_micros BIGINT NOT NULL DEFAULT 0")
    for table in ("model_usage_hourly", "org_usage_caps"):
        for statement in enable_org_rls(table):
            op.execute(statement)


def downgrade():
    for table in ("org_usage_caps", "model_usage_hourly"):
        for statement in disable_org_rls(table):
            op.execute(statement)
    op.execute("ALTER TABLE run_usage DROP COLUMN platform_cost_micros")
    op.execute("ALTER TABLE run_usage DROP COLUMN cost_micros")
    op.execute("DROP TABLE org_usage_caps")
    op.execute("DROP TABLE model_usage_hourly")
