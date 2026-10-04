"""Memory bền của agent (Spec 054): kho file ảo `/memories` theo (org, agent).

- `memory_files`: trạng thái hiện hành mỗi file (revision mới nhất, content, kích thước).
- `memory_file_revisions`: sổ lệnh append-only mỗi lần ghi (kể cả delete), cho audit và đọc lại
  đúng nội dung một revision mà citation cũ đang trỏ tới.

SQL tường minh, không import `persistence.schema`. Không backfill (kho mới khởi đầu rỗng).
"""
from alembic import op

revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE memory_files (
            org_id TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            path TEXT NOT NULL,
            revision INTEGER NOT NULL,
            content TEXT NOT NULL,
            content_sha256 TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_memory_files PRIMARY KEY (org_id, agent_id, path),
            CONSTRAINT memory_files_revision_positive CHECK (revision >= 1),
            CONSTRAINT memory_files_size_nonnegative CHECK (size_bytes >= 0)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE memory_file_revisions (
            org_id TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            path TEXT NOT NULL,
            revision INTEGER NOT NULL,
            operation TEXT NOT NULL,
            content TEXT,
            content_sha256 TEXT,
            size_bytes INTEGER,
            run_id TEXT,
            edited_by TEXT,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_memory_file_revisions PRIMARY KEY (org_id, agent_id, path, revision),
            CONSTRAINT memory_file_revisions_revision_positive CHECK (revision >= 1),
            CONSTRAINT memory_file_revisions_operation
                CHECK (operation IN ('create', 'str_replace', 'insert', 'delete', 'rename')),
            CONSTRAINT fk_memory_file_revisions_org_id_run_id_runs FOREIGN KEY (org_id, run_id)
                REFERENCES runs (org_id, run_id)
        )
        """
    )
    op.execute("CREATE INDEX ix_memory_file_revisions_org_agent_created "
               "ON memory_file_revisions (org_id, agent_id, created_at)")


def downgrade():
    op.execute("DROP TABLE memory_file_revisions")
    op.execute("DROP TABLE memory_files")
