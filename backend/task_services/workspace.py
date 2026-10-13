"""Workspace của từng người (Spec 068): thẻ widget cá nhân, thẻ dùng chung của Template, bố cục và trạng thái thẻ.

Quyền (mọi quyết định qua `PlatformServices.authorize`, có audit):

- Đọc/ghi workspace của chính mình: owner rule S2 `preference.read` / `preference.write` trên principal của viewer. Không
  có route đọc/ghi workspace của người khác; `widget_id` hay `ref` không thuộc viewer → 404 (che sự tồn tại).
- Tạo thẻ / version mới từ file hội thoại: thêm đúng kiểm như `GET /files/{id}/content` (thành viên + `conversation.read`,
  file agent theo câu trả lời đã chia sẻ); không đọc được → 404. Chỉ nhận file `.widget.html` do agent lưu (tool
  `widget_render`) và HTML qua `widget_html_problem`. **Server không nhận HTML từ client.**
- Thẻ Template (`template:<widget_key>`): member thấy theo `roles` của thẻ (rỗng = mọi member) ở Template hiện hành.

Version thẻ bất biến; dựng lại = version mới, state của version cũ không dùng nữa (Q1). Bố cục và state chống ghi đè
bằng `expected_version` (409 kèm bản hiện hành). Audit: `workspace.widget_created`, `workspace.widget_versioned`,
`workspace.widget_archived`, `workspace.widget_restored` — không ghi HTML hay state.
"""

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection, select

from api.errors import ApiError
from domain.canonical import content_digest
from governance.auth.actions import Action, ResourceType
from harness.runtime.types import WIDGET_FILE_SUFFIX, parse_widget_header, widget_html_problem
from persistence import workspace as repo
from persistence.audit import append_audit
from persistence.blobs import BlobNotFound, default_blob_store
from persistence.schema import role_memberships
from task_services.files import FileServices
from task_services.platform import Denied, NotFound
from template.model import TemplateWidget
from template.repository import current_pin, load_template

# Widget platform (component React của core, dữ liệu sống của API): bố cục chỉ lưu vị trí và cỡ (Spec 068, ngoài phạm vi).
PLATFORM_WIDGETS = ("platform:action", "platform:overview", "platform:agents", "platform:recent")
DEFAULT_PLATFORM_LAYOUT = ({"ref": "platform:action", "size": "m"}, {"ref": "platform:overview", "size": "m"},
                           {"ref": "platform:agents", "size": "l"})
# Q6: trần theo người / theo widget / theo bố cục; state bằng `MAX_STATE_CHARS` của web (HtmlCard.tsx).
MAX_WIDGETS = 100
MAX_VERSIONS = 50
MAX_LAYOUT_ITEMS = 50
MAX_STATE_CHARS = 20_000
MAX_TITLE_CHARS = 120
USER_PREFIX, TEMPLATE_PREFIX = "user:", "template:"


class WorkspaceConflict(Exception):
    """409 kèm bản hiện hành (`current`) để web gộp/áp lại rồi lưu lần nữa."""

    def __init__(self, code: str, message: str, current: dict[str, Any]) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.current = current


def _invalid(code: str, message: str) -> ApiError:
    return ApiError(422, code, message)


def state_chars(state: Any) -> int:
    """Độ dài JSON của state (gọn, giữ Unicode) — so với `MAX_STATE_CHARS`, như `JSON.stringify` ở web."""
    return len(json.dumps(state, ensure_ascii=False, separators=(",", ":")))


def _user_view(row: dict[str, Any]) -> dict[str, Any]:
    widget_id = row["widget_id"]
    return {
        "ref": f"{USER_PREFIX}{widget_id}", "widget_id": widget_id,
        "title": row["custom_title"] or row["version_title"], "version": row["current_version"],
        "revision": str(row["current_version"]), "html_sha256": row["html_sha256"], "size_bytes": row["size_bytes"],
        "source": {"kind": row["source_kind"], "file_id": row["source_file_id"],
                   "conversation_id": row["source_conversation_id"], "run_id": row["source_run_id"],
                   "agent_id": row["agent_id"], "prompt": row["prompt"]},
        "archived": row["archived_at"] is not None, "created_at": row["created_at"], "updated_at": row["updated_at"],
    }


def _template_view(widget: TemplateWidget) -> dict[str, Any]:
    return {"ref": f"{TEMPLATE_PREFIX}{widget.widget_key}", "widget_key": widget.widget_key, "title": widget.title,
            "description": widget.description, "default_size": widget.default_size,
            "default_in_workspace": widget.default_in_workspace, "revision": widget.file.sha256,
            "html_sha256": widget.file.sha256, "size_bytes": widget.file.size}


def _layout_view(items: list[dict[str, str]], version: int) -> dict[str, Any]:
    return {"items": [{"ref": item["ref"], "size": item["size"]} for item in items], "version": version}


class WorkspaceServices:
    def __init__(self, services: Any) -> None:
        self.services = services
        self.engine = services.engine

    # --- Quyền + dữ liệu tham chiếu ---

    def _context(self, caller: str, action: Action, *, payload: dict[str, Any] | None = None):
        context = self.services.viewer(caller)
        self.services.authorize(context, action, ResourceType.PREFERENCE, context.initiator_user_id,
                                payload_digest=content_digest(payload) if payload is not None else None)
        return context

    @staticmethod
    def _template_widgets(conn: Connection, org_id: str, principal_id: str) -> dict[str, TemplateWidget]:
        """Thẻ Template viewer thấy được (ref → thẻ), theo role của viewer ở Template hiện hành (Q3)."""
        pin = current_pin(conn, org_id)
        if pin is None:
            return {}
        widgets = load_template(conn, org_id, pin.version).widgets
        if not widgets:
            return {}
        roles = set(conn.execute(select(role_memberships.c.role_id).where(
            role_memberships.c.org_id == org_id, role_memberships.c.template_version == pin.version,
            role_memberships.c.principal_id == principal_id)).scalars())
        return {f"{TEMPLATE_PREFIX}{widget.widget_key}": widget for widget in widgets
                if not widget.roles or roles & set(widget.roles)}

    def _known_refs(self, conn: Connection, org_id: str, principal_id: str) -> tuple[dict[str, str], list[dict], dict]:
        """(ref → revision của mọi widget viewer thấy, widget cá nhân, thẻ Template). Platform không có revision."""
        users = repo.widget_rows(conn, org_id, principal_id)
        templates = self._template_widgets(conn, org_id, principal_id)
        revisions = {ref: "" for ref in PLATFORM_WIDGETS}
        revisions |= {f"{USER_PREFIX}{row['widget_id']}": str(row["current_version"]) for row in users}
        revisions |= {ref: widget.file.sha256 for ref, widget in templates.items()}
        return revisions, users, templates

    def _revision(self, conn: Connection, org_id: str, principal_id: str, ref: str) -> str | None:
        """Revision của một thẻ viewer thấy được (chỉ đọc Template khi ref là thẻ Template — lưu state chạy thường xuyên)."""
        if ref.startswith(USER_PREFIX):
            rows = repo.widget_rows(conn, org_id, principal_id, widget_id=ref.removeprefix(USER_PREFIX))
            return str(rows[0]["current_version"]) if rows else None
        if ref.startswith(TEMPLATE_PREFIX):
            widget = self._template_widgets(conn, org_id, principal_id).get(ref)
            return widget.file.sha256 if widget is not None else None
        return None

    @staticmethod
    def _default_layout(templates: dict[str, TemplateWidget]) -> list[dict[str, str]]:
        """Bố cục khi người chưa lưu lần nào: platform mặc định + thẻ Template `default_in_workspace` (Spec 068 §1)."""
        items = [dict(item) for item in DEFAULT_PLATFORM_LAYOUT]
        items += [{"ref": ref, "size": widget.default_size} for ref, widget in templates.items()
                  if widget.default_in_workspace]
        return items[:MAX_LAYOUT_ITEMS]

    def _current_layout(self, conn: Connection, org_id: str, principal_id: str, revisions: dict[str, str],
                        templates: dict[str, TemplateWidget], *, lock: bool = False) -> tuple[list[dict], int]:
        """Bố cục hiện hành, bỏ mục không còn tồn tại (widget đã lưu trữ, thẻ Template đã gỡ hoặc hết role)."""
        stored = repo.load_layout(conn, org_id, principal_id, lock=lock)
        items, version = (stored.items, stored.version) if stored is not None else (self._default_layout(templates), 0)
        return [item for item in items if item.get("ref") in revisions], version

    # --- Đọc ---

    def view(self, caller: str) -> dict[str, Any]:
        context = self._context(caller, Action.PREFERENCE_READ)
        org, me = context.org_id, context.initiator_user_id
        with self.engine.connect() as conn:
            revisions, users, templates = self._known_refs(conn, org, me)
            items, version = self._current_layout(conn, org, me, revisions, templates)
            states = {}
            for row in repo.load_states(conn, org, me):
                if row["ref"] not in revisions:
                    continue
                # Q1: state của version cũ (thẻ đã dựng lại) không trả nữa; version của dòng vẫn trả để lưu tiếp.
                current = row["widget_version"] == revisions[row["ref"]]
                states[row["ref"]] = {"state": row["state"] if current else None, "version": row["version"],
                                      "widget_version": row["widget_version"] if current else None}
        return {"layout": _layout_view(items, version), "widgets": [_user_view(row) for row in users],
                "template_widgets": [_template_view(widget) for widget in templates.values()], "states": states}

    def content(self, caller: str, ref: str) -> tuple[str, bytes]:
        """(sha256, HTML của thẻ — bỏ dòng đầu) của version hiện hành; ref không thuộc viewer → NotFound."""
        context = self._context(caller, Action.PREFERENCE_READ)
        org, me = context.org_id, context.initiator_user_id
        with self.engine.connect() as conn:
            digest = None
            if ref.startswith(USER_PREFIX):
                rows = repo.widget_rows(conn, org, me, widget_id=ref.removeprefix(USER_PREFIX))
                digest = rows[0]["html_sha256"] if rows else None
            elif ref.startswith(TEMPLATE_PREFIX):
                widget = self._template_widgets(conn, org, me).get(ref)
                digest = widget.file.sha256 if widget is not None else None
        if digest is None:
            raise NotFound(ref)
        try:
            raw = default_blob_store().get(org, digest)
        except BlobNotFound:
            raise ApiError(410, "widget_content_missing", "Nội dung thẻ không còn trong kho.") from None
        _, html = parse_widget_header(raw.decode("utf-8", errors="replace"))
        return digest, html.encode("utf-8")

    # --- Bố cục ---

    def save_layout(self, caller: str, *, items: list[dict[str, str]], expected_version: int) -> dict[str, Any]:
        context = self._context(caller, Action.PREFERENCE_WRITE,
                                payload={"operation": "workspace.layout", "items": items, "version": expected_version})
        org, me = context.org_id, context.initiator_user_id
        refs = [item["ref"] for item in items]
        if len(set(refs)) != len(refs):
            raise _invalid("layout_invalid", "Bố cục có widget trùng.")
        if len(items) > MAX_LAYOUT_ITEMS:
            raise _invalid("layout_invalid", f"Bố cục tối đa {MAX_LAYOUT_ITEMS} widget.")
        with self.engine.begin() as conn:
            revisions, _, templates = self._known_refs(conn, org, me)
            current, version = self._current_layout(conn, org, me, revisions, templates, lock=True)
            if expected_version != version:
                raise WorkspaceConflict("version_conflict", "Bố cục đã được sửa ở nơi khác (tab hoặc máy khác).",
                                        _layout_view(current, version))
            unknown = [ref for ref in refs if ref not in revisions]
            if unknown:
                raise _invalid("layout_invalid", f"Widget không tồn tại hoặc không thuộc bạn: {unknown[0]}")
            saved = repo.save_layout(conn, org, me, items, version)
            if saved is None:  # dòng vừa được tab khác tạo (chưa có dòng nên không khóa được)
                stored = repo.load_layout(conn, org, me)
                raise WorkspaceConflict("version_conflict", "Bố cục đã được sửa ở nơi khác (tab hoặc máy khác).",
                                        _layout_view(stored.items if stored else current, stored.version if stored else 0))
        return _layout_view(items, saved)

    def _add_to_layout(self, conn: Connection, org: str, me: str, ref: str, size: str) -> dict[str, Any]:
        """Chèn `ref` vào đầu bố cục (đã có thì giữ chỗ) trong transaction của caller."""
        revisions, _, templates = self._known_refs(conn, org, me)
        items, version = self._current_layout(conn, org, me, revisions | {ref: ""}, templates, lock=True)
        if any(item["ref"] == ref for item in items):
            return _layout_view(items, version)
        if len(items) >= MAX_LAYOUT_ITEMS:
            raise _invalid("layout_full", f"Workspace đã có {MAX_LAYOUT_ITEMS} widget; ẩn bớt rồi ghim lại.")
        items = [{"ref": ref, "size": size}, *items]
        saved = repo.save_layout(conn, org, me, items, version)
        if saved is None:
            raise WorkspaceConflict("version_conflict", "Bố cục đã được sửa ở nơi khác; thử lại.", _layout_view(items, version))
        return _layout_view(items, saved)

    def _remove_from_layout(self, conn: Connection, org: str, me: str, ref: str) -> None:
        stored = repo.load_layout(conn, org, me, lock=True)
        if stored is not None and any(item.get("ref") == ref for item in stored.items):
            repo.save_layout(conn, org, me, [item for item in stored.items if item.get("ref") != ref], stored.version)

    # --- Thẻ cá nhân ---

    def _widget_file(self, caller: str, file_id: str) -> tuple[dict[str, Any], bytes, str, str]:
        """(dòng file, byte, tiêu đề, HTML) của file thẻ, đọc theo đúng quyền `GET /files/{id}/content`."""
        try:
            row, content = FileServices(self.services).content(caller, file_id)
        except (Denied, NotFound):
            raise NotFound(file_id) from None  # không đọc được = như không tồn tại (không lộ file của người khác)
        if not str(row["name"]).endswith(WIDGET_FILE_SUFFIX) or row.get("origin") != "agent":
            raise _invalid("not_a_widget_file", "Chỉ ghim được thẻ widget agent dựng (file .widget.html của tool "
                                                "widget_render).")
        header, html = parse_widget_header(content.decode("utf-8", errors="replace"))
        problem = widget_html_problem(html)
        if problem:
            raise _invalid("widget_html_invalid", problem)
        title = str((header or {}).get("title") or "").strip() or str(row["name"]).removesuffix(WIDGET_FILE_SUFFIX)
        return row, content, title[:MAX_TITLE_CHARS], html

    @staticmethod
    def _source(row: dict[str, Any], prompt: str | None) -> repo.VersionSource:
        return repo.VersionSource(kind="widget_render", file_id=row["file_id"], conversation_id=row["conversation_id"],
                                  run_id=row.get("source_run_id"), agent_id=row.get("agent_id"),
                                  prompt=(prompt or None) and prompt[:1000])

    def create_widget(self, caller: str, *, file_id: str, add_to_layout: bool = True, size: str = "m",
                      prompt: str | None = None) -> dict[str, Any]:
        """Version 1 từ file thẻ; ghim lại đúng file đó trả widget đã có (không tạo trùng). `add_to_layout` chèn đầu bố
        cục trong cùng transaction."""
        context = self._context(caller, Action.PREFERENCE_WRITE,
                                payload={"operation": "workspace.widget_create", "file_id": file_id})
        org, me = context.org_id, context.initiator_user_id
        row, content, title, _ = self._widget_file(caller, file_id)
        default_blob_store().put(org, content)  # Spec 064: blob trước, dòng sau (dòng file cũ có thể chưa ra kho)
        with self.engine.begin() as conn:
            repo.lock_owner(conn, org, me)
            widget_id = repo.find_by_source_file(conn, org, me, file_id)
            if widget_id is None:
                if repo.count_active(conn, org, me) >= MAX_WIDGETS:
                    raise _invalid("too_many_widgets", f"Tối đa {MAX_WIDGETS} widget; xoá bớt widget cũ trong thư viện.")
                widget_id = repo.new_widget_id()
                repo.insert_widget(conn, org_id=org, owner_id=me, widget_id=widget_id)
                repo.insert_version(conn, org_id=org, widget_id=widget_id, version=1, title=title, sha256=row["sha256"],
                                    size_bytes=len(content), source=self._source(row, prompt), created_by=me)
                append_audit(conn, org_id=org, actor_id=me, event="workspace.widget_created", resource_type="widget",
                             resource_id=widget_id, decision="allow", reason_code="widget_render")
            layout = self._add_to_layout(conn, org, me, f"{USER_PREFIX}{widget_id}", size) if add_to_layout else None
            widget = repo.widget_rows(conn, org, me, widget_id=widget_id)[0]
            if layout is None:
                revisions, _, templates = self._known_refs(conn, org, me)
                layout = _layout_view(*self._current_layout(conn, org, me, revisions, templates))
        return {"widget": _user_view(widget), "layout": layout}

    def add_version(self, caller: str, widget_id: str, *, file_id: str, prompt: str | None = None) -> dict[str, Any]:
        """"Dựng lại": version mới từ file thẻ mới; version cũ giữ nguyên (bất biến)."""
        context = self._context(caller, Action.PREFERENCE_WRITE,
                                payload={"operation": "workspace.widget_version", "widget_id": widget_id,
                                         "file_id": file_id})
        org, me = context.org_id, context.initiator_user_id
        with self.engine.connect() as conn:
            if not repo.widget_rows(conn, org, me, widget_id=widget_id):
                raise NotFound(widget_id)  # widget của người khác / đã lưu trữ: như không tồn tại
        row, content, title, _ = self._widget_file(caller, file_id)
        default_blob_store().put(org, content)
        with self.engine.begin() as conn:
            rows = repo.widget_rows(conn, org, me, widget_id=widget_id, lock=True)
            if not rows:
                raise NotFound(widget_id)
            current = rows[0]
            if current["source_file_id"] != file_id:
                if repo.version_count(conn, org, widget_id) >= MAX_VERSIONS:
                    raise _invalid("too_many_versions", f"Mỗi widget tối đa {MAX_VERSIONS} version.")
                version = current["current_version"] + 1
                repo.insert_version(conn, org_id=org, widget_id=widget_id, version=version, title=title,
                                    sha256=row["sha256"], size_bytes=len(content), source=self._source(row, prompt),
                                    created_by=me)
                repo.update_widget(conn, org, widget_id, current_version=version)
                append_audit(conn, org_id=org, actor_id=me, event="workspace.widget_versioned", resource_type="widget",
                             resource_id=widget_id, decision="allow", reason_code=f"version_{version}")
            widget = repo.widget_rows(conn, org, me, widget_id=widget_id)[0]
        return {"widget": _user_view(widget)}

    def patch_widget(self, caller: str, widget_id: str, *, title: str | None = None,
                     archived: bool | None = None) -> dict[str, Any]:
        """Đổi tên hiển thị / lưu trữ (xoá mềm, gỡ khỏi bố cục) / khôi phục."""
        context = self._context(caller, Action.PREFERENCE_WRITE,
                                payload={"operation": "workspace.widget_patch", "widget_id": widget_id, "title": title,
                                         "archived": archived})
        org, me = context.org_id, context.initiator_user_id
        with self.engine.begin() as conn:
            repo.lock_owner(conn, org, me)
            rows = repo.widget_rows(conn, org, me, widget_id=widget_id, include_archived=True, lock=True)
            if not rows:
                raise NotFound(widget_id)
            row = rows[0]
            changes: dict[str, Any] = {}
            if title is not None and title.strip() != (row["custom_title"] or ""):
                changes["title"] = title.strip()[:MAX_TITLE_CHARS]
            ref = f"{USER_PREFIX}{widget_id}"
            if archived is True and row["archived_at"] is None:
                changes["archived_at"] = datetime.now(UTC)
                self._remove_from_layout(conn, org, me, ref)
                append_audit(conn, org_id=org, actor_id=me, event="workspace.widget_archived", resource_type="widget",
                             resource_id=widget_id, decision="allow", reason_code="archived")
            elif archived is False and row["archived_at"] is not None:
                if repo.count_active(conn, org, me) >= MAX_WIDGETS:
                    raise _invalid("too_many_widgets", f"Tối đa {MAX_WIDGETS} widget; xoá bớt widget cũ trong thư viện.")
                changes["archived_at"] = None
                append_audit(conn, org_id=org, actor_id=me, event="workspace.widget_restored", resource_type="widget",
                             resource_id=widget_id, decision="allow", reason_code="restored")
            if changes:
                repo.update_widget(conn, org, widget_id, **changes)
            widget = repo.widget_rows(conn, org, me, widget_id=widget_id, include_archived=True)[0]
        return {"widget": _user_view(widget)}

    # --- Trạng thái thẻ ---

    def save_state(self, caller: str, ref: str, *, state: Any, widget_version: str,
                   expected_version: int) -> dict[str, Any]:
        """State thẻ gửi lên (`caiCard.saveState`) cho đúng version của thẻ; lệch version state → 409 kèm bản hiện hành."""
        context = self._context(caller, Action.PREFERENCE_WRITE,
                                payload={"operation": "workspace.state", "ref": ref, "version": expected_version})
        org, me = context.org_id, context.initiator_user_id
        if state_chars(state) > MAX_STATE_CHARS:
            raise ApiError(413, "state_too_large", f"Trạng thái thẻ vượt {MAX_STATE_CHARS} ký tự.")
        with self.engine.begin() as conn:
            revision = self._revision(conn, org, me, ref)
            if not revision:  # không thấy được, hoặc widget platform (không có state)
                raise NotFound(ref)
            row = repo.load_state(conn, org, me, ref, lock=True)
            version = row["version"] if row is not None else 0

            def current() -> dict[str, Any]:
                fresh = row is not None and row["widget_version"] == revision
                return {"state": row["state"] if fresh else None, "version": version,
                        "widget_version": row["widget_version"] if fresh else None}

            if widget_version != revision:
                raise WorkspaceConflict("widget_version_conflict", "Thẻ đã được dựng lại; tải lại workspace.", current())
            if expected_version != version:
                raise WorkspaceConflict("version_conflict", "Trạng thái thẻ đã được sửa ở nơi khác.", current())
            saved = repo.save_state(conn, org, me, ref, state=state, widget_version=revision, current_version=version)
            if saved is None:
                fresh = repo.load_state(conn, org, me, ref)
                raise WorkspaceConflict("version_conflict", "Trạng thái thẻ đã được sửa ở nơi khác.", {
                    "state": fresh["state"] if fresh and fresh["widget_version"] == revision else None,
                    "version": fresh["version"] if fresh else 0,
                    "widget_version": fresh["widget_version"] if fresh and fresh["widget_version"] == revision else None})
        return {"state": state, "version": saved, "widget_version": revision}
