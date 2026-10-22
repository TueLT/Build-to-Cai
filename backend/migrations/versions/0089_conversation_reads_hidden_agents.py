"""Đã đọc tới đâu và agent ẩn khỏi thanh bên (Spec 140 §6, AC-3, AG-4): `conversation_reads`, `agent_sidebar_hidden`.

`conversation_reads`: mỗi (hội thoại, người) một dòng, `last_read_sequence` là `messages.sequence` lớn nhất người đó đã
thấy; tin của người khác (agent, người được mời) sau mốc đó là "chưa đọc". Hội thoại có sẵn được backfill đã đọc tới tin
cuối cho người tạo, để lần mở app đầu sau migration không biến mọi hội thoại thành chưa đọc. `agent_sidebar_hidden`: agent
mỗi người ẩn khỏi nhóm "Agent & cuộc trò chuyện" (không FK tới agent vì agent sống trong Template version, như
`agent_pins`). Cả hai bảng bật policy tenant (Spec 110); backfill chạy trước khi bật. SQL tường minh, không import
`persistence.schema`.
"""
from alembic import op

from persistence.rls import disable_org_rls, enable_org_rls

revision = "0089"
down_revision = "0087"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE conversation_reads (
            org_id TEXT NOT NULL,
            conversation_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            last_read_sequence BIGINT NOT NULL,
            read_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_conversation_reads PRIMARY KEY (org_id, conversation_id, principal_id),
            CONSTRAINT ck_conversation_reads_last_read_sequence_non_negative CHECK (last_read_sequence >= 0),
            CONSTRAINT fk_conversation_reads_org_id_conversation_id_conversations FOREIGN KEY (org_id, conversation_id)
                REFERENCES conversations (org_id, conversation_id),
            CONSTRAINT fk_conversation_reads_org_id_principal_id_principals FOREIGN KEY (org_id, principal_id)
                REFERENCES principals (org_id, principal_id)
        )
        """
    )
    op.execute(
        """
        INSERT INTO conversation_reads (org_id, conversation_id, principal_id, last_read_sequence)
        SELECT c.org_id, c.conversation_id, c.created_by, COALESCE(MAX(m.sequence), 0)
        FROM conversations c
        JOIN principals p ON p.org_id = c.org_id AND p.principal_id = c.created_by
        LEFT JOIN messages m ON m.org_id = c.org_id AND m.conversation_id = c.conversation_id
        GROUP BY c.org_id, c.conversation_id, c.created_by
        """
    )
    op.execute(
        """
        CREATE TABLE agent_sidebar_hidden (
            org_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_agent_sidebar_hidden PRIMARY KEY (org_id, principal_id, agent_id),
            CONSTRAINT fk_agent_sidebar_hidden_org_id_principal_id_principals FOREIGN KEY (org_id, principal_id)
                REFERENCES principals (org_id, principal_id)
        )
        """
    )
    for table in ("conversation_reads", "agent_sidebar_hidden"):
        for statement in enable_org_rls(table):
            op.execute(statement)


def downgrade():
    for table in ("agent_sidebar_hidden", "conversation_reads"):
        for statement in disable_org_rls(table):
            op.execute(statement)
        op.execute(f"DROP TABLE {table}")
