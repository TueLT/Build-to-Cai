"""Chế độ duyệt theo người dùng (Spec 054 §1, slice 2).

- `user_preferences`: preference chung của một người trong org (khóa `(org_id, principal_id)`, FK như `agent_pins`);
  hiện chỉ có `approval_mode` (`auto` | `plan_first`). Không có dòng = `auto`. `version` tăng mỗi lần lưu
  (`expected_version` chống ghi đè).
- `turn_requests.approval_mode`: chế độ pin lúc tạo request; cả cây run của request dùng giá trị này. Request đã có
  trước migration chạy theo hành vi cũ (kế hoạch chờ duyệt) nên được ghi `plan_first`; mặc định cho dòng mới là `auto`.
- `org_model_settings.auto_mode_disabled`: admin org tắt `auto` cho cả org (Spec 033) — request mới của mọi người chạy
  `plan_first`.
- `run_plans.version`: tăng mỗi lần kế hoạch đổi (ghi/tự áp dụng/đổi trạng thái) — `aggregate_version` của event
  `run.plan_updated`.

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE user_preferences (
            org_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            approval_mode TEXT NOT NULL,
            version INTEGER DEFAULT 1 NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_user_preferences PRIMARY KEY (org_id, principal_id),
            CONSTRAINT ck_user_preferences_approval_mode CHECK (approval_mode IN ('auto', 'plan_first')),
            CONSTRAINT ck_user_preferences_version_positive CHECK (version >= 1),
            CONSTRAINT fk_user_preferences_org_id_principal_id_principals FOREIGN KEY (org_id, principal_id)
                REFERENCES principals (org_id, principal_id)
        )
        """
    )
    # Dòng cũ: `plan_first` (hành vi trước Spec 054); dòng mới mặc định `auto`.
    op.execute("ALTER TABLE turn_requests ADD COLUMN approval_mode TEXT DEFAULT 'plan_first' NOT NULL")
    op.execute("ALTER TABLE turn_requests ALTER COLUMN approval_mode SET DEFAULT 'auto'")
    op.execute("ALTER TABLE turn_requests ADD CONSTRAINT ck_turn_requests_approval_mode "
               "CHECK (approval_mode IN ('auto', 'plan_first'))")
    op.execute("ALTER TABLE org_model_settings ADD COLUMN auto_mode_disabled BOOLEAN DEFAULT false NOT NULL")
    op.execute("ALTER TABLE run_plans ADD COLUMN version INTEGER DEFAULT 1 NOT NULL")


def downgrade():
    op.execute("ALTER TABLE run_plans DROP COLUMN version")
    op.execute("ALTER TABLE org_model_settings DROP COLUMN auto_mode_disabled")
    op.execute("ALTER TABLE turn_requests DROP CONSTRAINT ck_turn_requests_approval_mode")
    op.execute("ALTER TABLE turn_requests DROP COLUMN approval_mode")
    op.execute("DROP TABLE user_preferences")
