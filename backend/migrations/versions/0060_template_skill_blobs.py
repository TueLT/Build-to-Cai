"""File `scripts/`/`assets/` của skill trong kho blob (Spec 063 §3, C1).

- `template_blobs(org_id, digest, template_version)`: digest (sha256) mà một Template version tham chiếu; ghi cùng
  transaction với version (`template.store`). `BlobGarbageCollector` coi digest còn dòng ở đây là còn sống — run đã pin
  version cũ vẫn đọc/mount được file của skill.
- Version cũ không có file skill nào (skill trước đây là file Markdown phẳng) nên không cần backfill.

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0060"
down_revision = "0059"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE template_blobs (
            org_id TEXT NOT NULL,
            digest TEXT NOT NULL,
            template_version INTEGER NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_template_blobs PRIMARY KEY (org_id, digest, template_version),
            CONSTRAINT fk_template_blobs_org_id_template_version_template_versions
                FOREIGN KEY (org_id, template_version) REFERENCES template_versions (org_id, version)
        )
    """)


def downgrade():
    op.execute("DROP TABLE template_blobs")
