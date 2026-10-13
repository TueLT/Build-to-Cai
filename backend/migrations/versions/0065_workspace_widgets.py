"""Widget, bố cục và trạng thái thẻ của workspace theo người (Spec 068 §1).

- `workspace_widgets`: thẻ cá nhân (HTML agent dựng bằng `widget_render`), một dòng mỗi thẻ; `current_version` trỏ version
  hiện hành, `title` là tên người dùng tự đặt (NULL = tiêu đề của version), `archived_at` = xoá mềm khỏi thư viện.
- `workspace_widget_versions`: mỗi lần dựng lại là một version mới **bất biến** (trigger chặn UPDATE/DELETE như
  `template_versions`). Byte HTML ở kho blob theo (org, `html_sha256`) (Spec 064); cột nguồn (`source_file_id`,
  `source_conversation_id`, `source_run_id`, `agent_id`, `prompt`) chỉ để truy nguồn, **không** có foreign key về hội thoại
  hay file — xoá hội thoại/file (`dev:clear-chats`) không xoá widget.
- `workspace_layouts`: bố cục của mỗi người (`items` = `[{ref, size}]`), `version` chống ghi đè giữa hai tab.
- `workspace_widget_states`: `state` JSON thẻ gửi lên theo (người, `ref`), gắn với version của thẻ (`widget_version`: số
  version của thẻ cá nhân, sha256 của thẻ Template), `version` chống ghi đè.

Chỉ thêm bảng, không chuyển dữ liệu (bản dựng thử lưu ở localStorage, không nhập — Spec 068 Q4). Hạ cấp xoá bảng; blob
HTML để GC dọn. SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0065"
down_revision = "0064"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE workspace_widgets (
            org_id TEXT NOT NULL,
            widget_id TEXT NOT NULL,
            owner_principal_id TEXT NOT NULL,
            current_version INTEGER NOT NULL,
            title TEXT,
            archived_at TIMESTAMP WITH TIME ZONE,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_workspace_widgets PRIMARY KEY (org_id, widget_id),
            CONSTRAINT ck_workspace_widgets_current_version_positive CHECK (current_version >= 1),
            CONSTRAINT ck_workspace_widgets_title_length CHECK (title IS NULL OR char_length(title) BETWEEN 1 AND 120),
            CONSTRAINT fk_workspace_widgets_org_id_owner_principal_id_principals FOREIGN KEY (org_id, owner_principal_id)
                REFERENCES principals (org_id, principal_id)
        )
        """
    )
    op.execute("CREATE INDEX ix_workspace_widgets_org_owner ON workspace_widgets (org_id, owner_principal_id)")
    op.execute(
        """
        CREATE TABLE workspace_widget_versions (
            org_id TEXT NOT NULL,
            widget_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            title TEXT NOT NULL,
            html_sha256 TEXT NOT NULL,
            size_bytes BIGINT NOT NULL,
            source_kind TEXT NOT NULL,
            source_file_id TEXT,
            source_conversation_id TEXT,
            source_run_id TEXT,
            agent_id TEXT,
            prompt TEXT,
            created_by TEXT NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_workspace_widget_versions PRIMARY KEY (org_id, widget_id, version),
            CONSTRAINT ck_workspace_widget_versions_version_positive CHECK (version >= 1),
            CONSTRAINT ck_workspace_widget_versions_title_length CHECK (char_length(title) BETWEEN 1 AND 120),
            CONSTRAINT ck_workspace_widget_versions_size_nonnegative CHECK (size_bytes >= 0),
            CONSTRAINT ck_workspace_widget_versions_source_kind CHECK (source_kind IN ('widget_render')),
            CONSTRAINT fk_workspace_widget_versions_org_id_widget_id_workspace_widgets FOREIGN KEY (org_id, widget_id)
                REFERENCES workspace_widgets (org_id, widget_id),
            CONSTRAINT fk_workspace_widget_versions_org_id_created_by_principals FOREIGN KEY (org_id, created_by)
                REFERENCES principals (org_id, principal_id)
        )
        """
    )
    op.execute(
        """CREATE FUNCTION prevent_workspace_widget_version_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'workspace_widget_versions is immutable'; END; $$"""
    )
    op.execute(
        "CREATE TRIGGER workspace_widget_versions_immutable BEFORE UPDATE OR DELETE ON workspace_widget_versions"
        " FOR EACH ROW EXECUTE FUNCTION prevent_workspace_widget_version_mutation()"
    )
    op.execute(
        """
        CREATE TABLE workspace_layouts (
            org_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            items JSONB NOT NULL,
            version INTEGER NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_workspace_layouts PRIMARY KEY (org_id, principal_id),
            CONSTRAINT ck_workspace_layouts_version_positive CHECK (version >= 1),
            CONSTRAINT fk_workspace_layouts_org_id_principal_id_principals FOREIGN KEY (org_id, principal_id)
                REFERENCES principals (org_id, principal_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE workspace_widget_states (
            org_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            ref TEXT NOT NULL,
            widget_version TEXT NOT NULL,
            state JSONB,
            version INTEGER NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_workspace_widget_states PRIMARY KEY (org_id, principal_id, ref),
            CONSTRAINT ck_workspace_widget_states_version_positive CHECK (version >= 1),
            CONSTRAINT fk_workspace_widget_states_org_id_principal_id_principals FOREIGN KEY (org_id, principal_id)
                REFERENCES principals (org_id, principal_id)
        )
        """
    )


def downgrade():
    op.execute("DROP TABLE workspace_widget_states")
    op.execute("DROP TABLE workspace_layouts")
    op.execute("DROP TABLE workspace_widget_versions")
    op.execute("DROP FUNCTION prevent_workspace_widget_version_mutation()")
    op.execute("DROP TABLE workspace_widgets")
