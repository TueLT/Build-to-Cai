"""Thông báo ngoài app (Spec 168): `push_subscriptions`, `principal_presence`, `agent_notification_mutes`,
`notification_deliveries`; cột `notifications.source_agent_id` và index thông báo chưa đọc theo thời điểm tạo.

- `push_subscriptions`: thiết bị nhận web push của một người (endpoint của dịch vụ push trình duyệt + khóa mã hóa của thiết
  bị); endpoint duy nhất trong org.
- `principal_presence`: lần cuối một thiết bị của người dùng có tab cAI hiện và đang focus (một dòng mỗi thiết bị).
- `agent_notification_mutes`: agent mà người dùng tắt thông báo ngoài app.
- `notification_deliveries`: kết quả xét một thông báo cho kênh `push`/`email` (gửi, bỏ qua có lý do, lỗi).

- `notifications.source_agent_id`: agent gây ra thông báo (công tắc theo agent); thông báo cũ để null.

Bốn bảng mới bật policy tenant (Spec 110). Không backfill. SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

from persistence.rls import disable_org_rls, enable_org_rls

revision = "0095"
down_revision = "0091"
branch_labels = None
depends_on = None

TABLES = ("push_subscriptions", "principal_presence", "agent_notification_mutes", "notification_deliveries")


def upgrade():
    op.execute(
        """
        CREATE TABLE push_subscriptions (
            subscription_id TEXT NOT NULL,
            org_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            endpoint TEXT NOT NULL,
            p256dh TEXT NOT NULL,
            auth TEXT NOT NULL,
            label TEXT DEFAULT '' NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            last_sent_at TIMESTAMP WITH TIME ZONE,
            last_error TEXT,
            CONSTRAINT pk_push_subscriptions PRIMARY KEY (subscription_id),
            CONSTRAINT uq_push_subscriptions_org_id_endpoint UNIQUE (org_id, endpoint),
            CONSTRAINT fk_push_subscriptions_org_id_principal_id_principals FOREIGN KEY (org_id, principal_id)
                REFERENCES principals (org_id, principal_id)
        )
        """
    )
    op.execute("CREATE INDEX ix_push_subscriptions_org_id_principal_id ON push_subscriptions (org_id, principal_id)")
    op.execute(
        """
        CREATE TABLE principal_presence (
            org_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            device_id TEXT NOT NULL,
            seen_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_principal_presence PRIMARY KEY (org_id, principal_id, device_id),
            CONSTRAINT fk_principal_presence_org_id_principal_id_principals FOREIGN KEY (org_id, principal_id)
                REFERENCES principals (org_id, principal_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE agent_notification_mutes (
            org_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_agent_notification_mutes PRIMARY KEY (org_id, principal_id, agent_id),
            CONSTRAINT fk_agent_notification_mutes_org_id_principal_id_principals FOREIGN KEY (org_id, principal_id)
                REFERENCES principals (org_id, principal_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE notification_deliveries (
            org_id TEXT NOT NULL,
            notification_id TEXT NOT NULL,
            channel TEXT NOT NULL,
            status TEXT NOT NULL,
            reason TEXT,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_notification_deliveries PRIMARY KEY (org_id, notification_id, channel),
            CONSTRAINT ck_notification_deliveries_channel_known CHECK (channel IN ('push', 'email')),
            CONSTRAINT ck_notification_deliveries_status_known CHECK (status IN ('sent', 'skipped', 'failed'))
        )
        """
    )
    for table in TABLES:
        for statement in enable_org_rls(table):
            op.execute(statement)
    op.execute("ALTER TABLE notifications ADD COLUMN source_agent_id TEXT")
    op.execute("CREATE INDEX ix_notifications_unread_created_at ON notifications (created_at) WHERE read_at IS NULL")


def downgrade():
    op.execute("DROP INDEX ix_notifications_unread_created_at")
    op.execute("ALTER TABLE notifications DROP COLUMN source_agent_id")
    for table in reversed(TABLES):
        for statement in disable_org_rls(table):
            op.execute(statement)
        op.execute(f"DROP TABLE {table}")
