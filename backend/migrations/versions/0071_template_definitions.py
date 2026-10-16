"""Org và định nghĩa Template (Spec 087 §2, giai đoạn 1).

- `orgs`: bản ghi org (org gốc: `parent_org_id` NULL; org con: cha là org gốc), ghim một định nghĩa (org sở hữu,
  template_id, version) kèm `slot_values`. CHECK: org gốc chỉ ghim định nghĩa của chính nó, org con chỉ ghim của cha.
- `template_defs`: định nghĩa Template theo org sở hữu, định dạng 3 (không có `org_id`, `org:self`, `slot:NAME`), bất
  biến bằng trigger như `template_versions`.
- `template_def_blobs`: byte file skill/artifact mà một version định nghĩa tham chiếu (GC kho blob giữ lại).

Chuyển dữ liệu cũ (không bắt seed lại): mỗi org có `template_current` thành org gốc, ghim định nghĩa version 1 chép từ
version hiện hành — bỏ `org_id`, `format_version` 3, chuỗi `org:<org_id>` của chính org → `org:self`; giá trị `env:` giữ
nguyên (không có slot). Digest tính như `template.definition.definition_digest`. `template_versions` không đổi: dựng lại
định nghĩa này cho đúng nội dung version hiện hành. `template_def_blobs` chép từ `template_blobs` của version đó.

Hạ cấp xóa ba bảng; `template_versions` còn nguyên nên runtime cũ chạy tiếp.

Số 0071, nối sau 0070 của main. SQL tường minh, không import `persistence.schema`.
"""
import json
from typing import Any

from alembic import op
from sqlalchemy import text

revision = "0071"
down_revision = "0070"
branch_labels = None
depends_on = None


def _definition(content: dict[str, Any]) -> dict[str, Any]:
    org_ref = f"org:{content['org_id']}"

    def walk(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: walk(item) for key, item in value.items()}
        if isinstance(value, list):
            return [walk(item) for item in value]
        return "org:self" if value == org_ref else value

    body = {key: walk(item) for key, item in content.items() if key not in ("org_id", "format_version")}
    return {"format_version": 3, **body}


def upgrade():
    op.execute(
        """
        CREATE TABLE orgs (
            org_id TEXT NOT NULL,
            parent_org_id TEXT,
            name TEXT NOT NULL,
            template_owner_org_id TEXT,
            template_id TEXT,
            template_version INTEGER,
            slot_values JSONB NOT NULL DEFAULT '{}'::jsonb,
            status TEXT NOT NULL DEFAULT 'active',
            created_by TEXT NOT NULL,
            version INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT pk_orgs PRIMARY KEY (org_id),
            CONSTRAINT fk_orgs_parent_org_id_orgs FOREIGN KEY (parent_org_id) REFERENCES orgs (org_id),
            CONSTRAINT ck_orgs_status_valid CHECK (status IN ('active', 'disabled')),
            CONSTRAINT ck_orgs_parent_not_self CHECK (parent_org_id IS NULL OR parent_org_id <> org_id),
            CONSTRAINT ck_orgs_template_pin_complete CHECK ((template_owner_org_id IS NULL) = (template_id IS NULL)
                AND (template_id IS NULL) = (template_version IS NULL)),
            CONSTRAINT ck_orgs_template_owner CHECK (template_owner_org_id IS NULL
                OR template_owner_org_id = COALESCE(parent_org_id, org_id))
        )
        """
    )
    op.execute(
        """
        CREATE TABLE template_defs (
            owner_org_id TEXT NOT NULL,
            template_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            content JSONB NOT NULL,
            digest TEXT NOT NULL,
            created_by TEXT NOT NULL,
            note TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT pk_template_defs PRIMARY KEY (owner_org_id, template_id, version),
            CONSTRAINT fk_template_defs_owner_org_id_orgs FOREIGN KEY (owner_org_id) REFERENCES orgs (org_id),
            CONSTRAINT ck_template_defs_version_positive CHECK (version >= 1),
            CONSTRAINT ck_template_defs_note_length CHECK (note IS NULL OR char_length(note) <= 500)
        )
        """
    )
    op.execute(
        """CREATE FUNCTION prevent_template_def_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'template_defs is immutable'; END; $$"""
    )
    op.execute(
        "CREATE TRIGGER template_defs_immutable BEFORE UPDATE OR DELETE ON template_defs"
        " FOR EACH ROW EXECUTE FUNCTION prevent_template_def_mutation()"
    )
    op.execute(
        """
        CREATE TABLE template_def_blobs (
            owner_org_id TEXT NOT NULL,
            template_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            digest TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT pk_template_def_blobs PRIMARY KEY (owner_org_id, template_id, version, digest),
            CONSTRAINT fk_template_def_blobs_template_defs FOREIGN KEY (owner_org_id, template_id, version)
                REFERENCES template_defs (owner_org_id, template_id, version)
        )
        """
    )
    op.execute(
        "ALTER TABLE orgs ADD CONSTRAINT fk_orgs_template_defs FOREIGN KEY (template_owner_org_id, template_id, "
        "template_version) REFERENCES template_defs (owner_org_id, template_id, version)"
    )
    _move_existing_templates()


def _move_existing_templates() -> None:
    from domain.canonical import content_digest  # cùng hàm với `definition_digest` của app

    conn = op.get_bind()
    rows = conn.execute(text(
        "SELECT v.org_id, v.version, v.template_id, v.content FROM template_current c "
        "JOIN template_versions v ON v.org_id = c.org_id AND v.version = c.version ORDER BY v.org_id"
    )).mappings().all()
    for row in rows:
        definition = _definition(row["content"])
        params = {"org": row["org_id"], "template": row["template_id"], "by": "migration-0071"}
        conn.execute(text("INSERT INTO orgs (org_id, name, created_by) VALUES (:org, :name, :by)"),
                     params | {"name": row["content"].get("name") or row["org_id"]})
        conn.execute(text(
            "INSERT INTO template_defs (owner_org_id, template_id, version, content, digest, created_by) "
            "VALUES (:org, :template, 1, CAST(:content AS jsonb), :digest, :by)"),
            params | {"content": json.dumps(definition, ensure_ascii=False), "digest": content_digest(definition)})
        conn.execute(text(
            "INSERT INTO template_def_blobs (owner_org_id, template_id, version, digest) "
            "SELECT :org, :template, 1, digest FROM template_blobs WHERE org_id = :org AND template_version = :version"),
            params | {"version": row["version"]})
        conn.execute(text(
            "UPDATE orgs SET template_owner_org_id = :org, template_id = :template, template_version = 1 "
            "WHERE org_id = :org"), params)


def downgrade():
    op.execute("ALTER TABLE orgs DROP CONSTRAINT fk_orgs_template_defs")
    op.execute("DROP TABLE template_def_blobs")
    op.execute("DROP TABLE template_defs")
    op.execute("DROP FUNCTION prevent_template_def_mutation()")
    op.execute("DROP TABLE orgs")
