"""Workspace của từng người (Spec 068): artifact cá nhân, thẻ dùng chung của Template, bố cục và trạng thái thẻ.

Quyền (mọi quyết định qua `PlatformServices.authorize`, có audit):

- Đọc/ghi workspace của chính mình: owner rule S2 `preference.read` / `preference.write` trên principal của viewer. Không
  có route đọc/ghi workspace của người khác; `artifact_id` hay `ref` không thuộc viewer → 404 (che sự tồn tại).
- Tạo thẻ / version mới từ file hội thoại: thêm đúng kiểm như `GET /files/{id}/content` (thành viên + `conversation.read`,
  file agent theo câu trả lời đã chia sẻ); không đọc được → 404. Chỉ nhận file `.artifact.html` do agent lưu (tool
  `artifact_render`) và HTML qua `artifact_html_problem`. **Server không nhận HTML từ client.**
- Thẻ Template (`template:<artifact_key>`): member thấy theo `roles` của thẻ (rỗng = mọi member) ở Template hiện hành.

Version thẻ bất biến; dựng lại = version mới, state của version cũ không dùng nữa (Q1). Bố cục và state chống ghi đè
bằng `expected_version` (409 kèm bản hiện hành). Audit: `artifact.created`, `artifact.versioned`,
`artifact.archived`, `artifact.restored`, `artifact.refreshed` — không ghi HTML, state hay số
liệu.

Số liệu làm mới được (§7): thẻ có `sources` (công thức lấy số: agent, tool đọc, args) — thẻ cá nhân lưu ở
`artifact_versions.data_sources` khi ghim (kiểm với Template hiện hành), thẻ Template khai ở dòng đầu file. "Làm
mới" (`refresh`) gọi lại các tool đó theo quyền của **người xem** (`task_services.artifact_refresh`) rồi lưu snapshot theo
người xem; không gọi model, không đổi bố cục hay state của thẻ.
"""

import json
import math
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import Connection, select

from api.errors import ApiError
from api.schemas.workspace import GRID_COLUMNS, MAX_ITEM_ROWS, MAX_LAYOUT_Y
from domain.canonical import content_digest
from governance.auth.actions import Action, ResourceType
from harness.runtime.types import (
    ARTIFACT_MAX_SOURCES, artifact_html_problem, artifact_stem, is_artifact_file_name, parse_artifact_header,
)
from persistence import workspace as repo
from persistence.audit import append_audit
from persistence.blobs import BlobNotFound, default_blob_store
from persistence.schema import role_memberships
from task_services.files import FileServices
from task_services.platform import Denied, NotFound
from task_services.artifact_refresh import ArtifactRefresher
from template.errors import TemplateNotConfigured
from template.model import Template, TemplateArtifact, ArtifactSource
from template.repository import current_pin, load_template
from template.validate import artifact_source_problem

# Widget platform (component React của core, dữ liệu sống của API): bố cục chỉ lưu vị trí và cỡ (Spec 068, ngoài phạm vi).
PLATFORM_WIDGETS = ("platform:action", "platform:overview", "platform:agents", "platform:recent")
# Cỡ khởi đầu s/m/l (`default_size` của thẻ Template, `size` khi ghim, bố cục cũ `{ref, size}`) → (w, h) ô lưới. Khớp
# `SIZE_GRID` của web (apps/web/src/components/workspace/intelligent/widgetSpec.ts) — sửa một bên thì sửa cả bên kia.
SIZE_GRID = {"s": (4, 6), "m": (6, 6), "l": (12, 9)}
# Bố cục platform khi người dùng chưa lưu lần nào, xếp bằng `pack_sizes`; khớp `DEFAULT_PLATFORM_SIZES` của web
# (workspaceLayout.ts).
DEFAULT_PLATFORM_SIZES = (("platform:action", "m"), ("platform:overview", "m"), ("platform:agents", "l"))
# Q6: trần theo người / theo widget / theo bố cục; state bằng `MAX_STATE_CHARS` của web (HtmlCard.tsx).
MAX_ARTIFACTS = 100
# Spec 084: version lưu trước khi đổi tên giữ `widget_render` (bất biến); API trả tên mới.
_LEGACY_SOURCE_KINDS = {"widget_render": "artifact_render"}
MAX_VERSIONS = 50
MAX_LAYOUT_ITEMS = 50
MAX_STATE_CHARS = 20_000
MAX_TITLE_CHARS = 120
USER_PREFIX, TEMPLATE_PREFIX = "user:", "template:"
# Spec 068 §7.3: bấm Làm mới dồn trong khoảng này (cùng người xem + cùng thẻ) → 429 `refresh_too_soon`.
REFRESH_COOLDOWN_SECONDS = 5
# Lần làm mới gần nhất theo (org, người xem, ref), theo đồng hồ của tiến trình API: chặn cả lúc lần trước còn đang chạy và
# lần trước mọi nguồn đều lỗi (không bump `fetched_at` của snapshot). Cùng kiểm với `fetched_at` trong DB (nhiều tiến trình).
_RECENT_REFRESH: dict[tuple[str, str, str], float] = {}
_RECENT_LOCK = threading.Lock()


def _parse_stamp(value: Any) -> datetime | None:
    """ISO 8601 (`data_as_of` ở header) → datetime có múi giờ; sai dạng → None."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


class RefreshTooSoon(Exception):
    """429 `refresh_too_soon`: còn `retry_after` giây nữa mới làm mới lại được."""

    def __init__(self, retry_after: int) -> None:
        super().__init__(f"refresh_too_soon:{retry_after}")
        self.retry_after = retry_after


@dataclass(frozen=True)
class _Card:
    """Thẻ viewer thấy được, đủ để làm mới: revision (như state), agent dựng thẻ (thẻ cá nhân), công thức lấy số."""

    ref: str
    kind: str  # "user" | "template"
    title: str
    revision: str
    html_sha256: str
    agent_id: str | None
    sources: tuple[ArtifactSource, ...]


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
    artifact_id = row["artifact_id"]
    return {
        "ref": f"{USER_PREFIX}{artifact_id}", "artifact_id": artifact_id,
        "title": row["custom_title"] or row["version_title"], "version": row["current_version"],
        "revision": str(row["current_version"]), "html_sha256": row["html_sha256"], "size_bytes": row["size_bytes"],
        "source": {"kind": _LEGACY_SOURCE_KINDS.get(row["source_kind"], row["source_kind"]), "file_id": row["source_file_id"],
                   "conversation_id": row["source_conversation_id"], "run_id": row["source_run_id"],
                   "agent_id": row["agent_id"], "prompt": row["prompt"]},
        "archived": row["archived_at"] is not None, "created_at": row["created_at"], "updated_at": row["updated_at"],
        "refreshable": bool(row.get("data_sources")),
    }


def _template_view(artifact: TemplateArtifact) -> dict[str, Any]:
    return {"ref": f"{TEMPLATE_PREFIX}{artifact.artifact_key}", "artifact_key": artifact.artifact_key, "title": artifact.title,
            "description": artifact.description, "default_size": artifact.default_size,
            "default_in_workspace": artifact.default_in_workspace, "revision": artifact.file.sha256,
            "html_sha256": artifact.file.sha256, "size_bytes": artifact.file.size, "refreshable": bool(artifact.sources)}


def _layout_view(items: list[dict[str, Any]], version: int) -> dict[str, Any]:
    return {"items": [{key: item[key] for key in ("ref", "x", "y", "w", "h")} for item in items], "version": version}


# --- Lưới của bố cục (Spec 068 §1): mỗi mục `{ref, x, y, w, h}` trên lưới 12 cột, widget dồn lên chỗ trống phía trên ---


def _collides(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]


def compact_layout(items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Dồn lên (float up, như "negative gravity" của Grafana): theo thứ tự hàng rồi cột, mỗi widget lên cao nhất còn
    trống; chồng lên widget đã xếp thì xuống ngay dưới widget đó. Cùng cách `verticalCompactor` của react-grid-layout ở
    web, nên bố cục server trả về là bố cục web vẽ. Kết quả theo thứ tự hàng rồi cột."""
    placed: list[dict[str, Any]] = []
    for item in sorted(items, key=lambda entry: (entry["y"], entry["x"])):
        current = dict(item)
        current["y"] = min(current["y"], max((other["y"] + other["h"] for other in placed), default=0))
        while current["y"] > 0 and not any(_collides({**current, "y": current["y"] - 1}, other) for other in placed):
            current["y"] -= 1
        while (hit := next((other for other in placed if _collides(current, other)), None)) is not None:
            current["y"] = hit["y"] + hit["h"]
        placed.append(current)
    return sorted(placed, key=lambda entry: (entry["y"], entry["x"]))


def pack_sizes(entries: Iterable[tuple[str, str]]) -> list[dict[str, Any]]:
    """Xếp widget theo thứ tự với cỡ khởi đầu s/m/l: trái sang phải, hết chỗ trong hàng thì xuống hàng (như lưới CSS 12
    cột cũ), rồi dồn lên. Dùng cho bố cục mặc định và đổi bố cục cũ `{ref, size}`."""
    items: list[dict[str, Any]] = []
    x = y = row_height = 0
    for ref, size in entries:
        w, h = SIZE_GRID.get(size, SIZE_GRID["m"])
        if x + w > GRID_COLUMNS:
            x, y, row_height = 0, y + row_height, 0
        items.append({"ref": ref, "x": x, "y": y, "w": w, "h": h})
        x += w
        row_height = max(row_height, h)
    return compact_layout(items)


def _clamp(value: int, low: int, high: int) -> int:
    return min(max(value, low), high)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def normalize_layout(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Bố cục đọc từ DB → bố cục hợp lệ, đã dồn lên. Bố cục lưu trước khi có lưới (`{ref, size}`) đổi ngay khi đọc,
    không migration: cỡ → `SIZE_GRID`, vị trí xếp theo thứ tự đã lưu (`pack_sizes`); lần lưu sau ghi dạng mới. Giá trị
    ngoài biên (sửa tay trong DB) bị kẹp vào lưới thay vì làm hỏng response."""
    entries = [item for item in items if isinstance(item, dict) and isinstance(item.get("ref"), str)]
    if any(not all(_is_int(item.get(key)) for key in ("x", "y", "w", "h")) for item in entries):
        return pack_sizes((item["ref"], str(item.get("size") or "m")) for item in entries)
    grid = []
    for item in entries:
        w = _clamp(item["w"], 1, GRID_COLUMNS)
        grid.append({"ref": item["ref"], "x": _clamp(item["x"], 0, GRID_COLUMNS - w),
                     "y": _clamp(item["y"], 0, MAX_LAYOUT_Y), "w": w, "h": _clamp(item["h"], 1, MAX_ITEM_ROWS)})
    return compact_layout(grid)


def pin_to_top(items: list[dict[str, Any]], ref: str, size: str) -> list[dict[str, Any]]:
    """Widget mới vào góc trên bên trái với cỡ khởi đầu `size`; widget khác dời xuống đúng bằng chiều cao của nó rồi dồn
    lên lại (widget không nằm dưới nó quay về chỗ cũ)."""
    w, h = SIZE_GRID.get(size, SIZE_GRID["m"])
    return compact_layout([{"ref": ref, "x": 0, "y": 0, "w": w, "h": h},
                           *({**item, "y": item["y"] + h} for item in items if item["ref"] != ref)])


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
    def _template_artifacts(conn: Connection, org_id: str, principal_id: str) -> dict[str, TemplateArtifact]:
        """Thẻ Template viewer thấy được (ref → thẻ), theo role của viewer ở Template hiện hành (Q3)."""
        pin = current_pin(conn, org_id)
        if pin is None:
            return {}
        artifacts = load_template(conn, org_id, pin.version).artifacts
        if not artifacts:
            return {}
        roles = set(conn.execute(select(role_memberships.c.role_id).where(
            role_memberships.c.org_id == org_id, role_memberships.c.template_version == pin.version,
            role_memberships.c.principal_id == principal_id)).scalars())
        return {f"{TEMPLATE_PREFIX}{artifact.artifact_key}": artifact for artifact in artifacts
                if not artifact.roles or roles & set(artifact.roles)}

    def _known_refs(self, conn: Connection, org_id: str, principal_id: str) -> tuple[dict[str, str], list[dict], dict]:
        """(ref → revision của mọi widget viewer thấy, artifact cá nhân, artifact Template). Platform không có revision."""
        users = repo.artifact_rows(conn, org_id, principal_id)
        templates = self._template_artifacts(conn, org_id, principal_id)
        revisions = {ref: "" for ref in PLATFORM_WIDGETS}
        revisions |= {f"{USER_PREFIX}{row['artifact_id']}": str(row["current_version"]) for row in users}
        revisions |= {ref: artifact.file.sha256 for ref, artifact in templates.items()}
        return revisions, users, templates

    def _revision(self, conn: Connection, org_id: str, principal_id: str, ref: str) -> str | None:
        """Revision của một thẻ viewer thấy được (chỉ đọc Template khi ref là thẻ Template — lưu state chạy thường xuyên)."""
        if ref.startswith(USER_PREFIX):
            rows = repo.artifact_rows(conn, org_id, principal_id, artifact_id=ref.removeprefix(USER_PREFIX))
            return str(rows[0]["current_version"]) if rows else None
        if ref.startswith(TEMPLATE_PREFIX):
            artifact = self._template_artifacts(conn, org_id, principal_id).get(ref)
            return artifact.file.sha256 if artifact is not None else None
        return None

    @staticmethod
    def _default_layout(templates: dict[str, TemplateArtifact]) -> list[dict[str, Any]]:
        """Bố cục khi người chưa lưu lần nào: platform mặc định + thẻ Template `default_in_workspace` với cỡ
        `default_size`, xếp theo thứ tự (Spec 068 §1)."""
        entries = [*DEFAULT_PLATFORM_SIZES, *((ref, artifact.default_size) for ref, artifact in templates.items()
                                              if artifact.default_in_workspace)]
        return pack_sizes(entries[:MAX_LAYOUT_ITEMS])

    def _current_layout(self, conn: Connection, org_id: str, principal_id: str, revisions: dict[str, str],
                        templates: dict[str, TemplateArtifact], *, lock: bool = False) -> tuple[list[dict], int]:
        """Bố cục hiện hành (dạng lưới, đã dồn lên), bỏ mục không còn tồn tại (artifact đã lưu trữ, artifact Template đã gỡ
        hoặc hết role)."""
        stored = repo.load_layout(conn, org_id, principal_id, lock=lock)
        items, version = (stored.items, stored.version) if stored is not None else (self._default_layout(templates), 0)
        return normalize_layout([item for item in items if item.get("ref") in revisions]), version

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
                current = row["artifact_version"] == revisions[row["ref"]]
                states[row["ref"]] = {"state": row["state"] if current else None, "version": row["version"],
                                      "artifact_version": row["artifact_version"] if current else None}
        return {"layout": _layout_view(items, version), "artifacts": [_user_view(row) for row in users],
                "template_artifacts": [_template_view(artifact) for artifact in templates.values()], "states": states}

    def content(self, caller: str, ref: str) -> tuple[str, bytes]:
        """(sha256, HTML của thẻ — bỏ dòng đầu) của version hiện hành; ref không thuộc viewer → NotFound."""
        context = self._context(caller, Action.PREFERENCE_READ)
        org, me = context.org_id, context.initiator_user_id
        with self.engine.connect() as conn:
            digest = None
            if ref.startswith(USER_PREFIX):
                rows = repo.artifact_rows(conn, org, me, artifact_id=ref.removeprefix(USER_PREFIX))
                digest = rows[0]["html_sha256"] if rows else None
            elif ref.startswith(TEMPLATE_PREFIX):
                artifact = self._template_artifacts(conn, org, me).get(ref)
                digest = artifact.file.sha256 if artifact is not None else None
        if digest is None:
            raise NotFound(ref)
        try:
            raw = default_blob_store().get(org, digest)
        except BlobNotFound:
            raise ApiError(410, "artifact_content_missing", "Nội dung thẻ không còn trong kho.") from None
        _, html = parse_artifact_header(raw.decode("utf-8", errors="replace"))
        return digest, html.encode("utf-8")

    # --- Bố cục ---

    def save_layout(self, caller: str, *, items: list[dict[str, Any]], expected_version: int) -> dict[str, Any]:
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
        """Đặt `ref` vào góc trên bên trái với cỡ khởi đầu `size`, widget khác dời xuống (đã có thì giữ chỗ), trong
        transaction của caller."""
        revisions, _, templates = self._known_refs(conn, org, me)
        items, version = self._current_layout(conn, org, me, revisions | {ref: ""}, templates, lock=True)
        if any(item["ref"] == ref for item in items):
            return _layout_view(items, version)
        if len(items) >= MAX_LAYOUT_ITEMS:
            raise _invalid("layout_full", f"Workspace đã có {MAX_LAYOUT_ITEMS} widget; ẩn bớt rồi ghim lại.")
        items = pin_to_top(items, ref, size)
        saved = repo.save_layout(conn, org, me, items, version)
        if saved is None:
            raise WorkspaceConflict("version_conflict", "Bố cục đã được sửa ở nơi khác; thử lại.", _layout_view(items, version))
        return _layout_view(items, saved)

    def _remove_from_layout(self, conn: Connection, org: str, me: str, ref: str) -> None:
        stored = repo.load_layout(conn, org, me, lock=True)
        if stored is not None and any(item.get("ref") == ref for item in stored.items):
            repo.save_layout(conn, org, me, [item for item in stored.items if item.get("ref") != ref], stored.version)

    # --- Thẻ cá nhân ---

    def _artifact_file(self, caller: str, file_id: str) -> tuple[dict[str, Any], bytes, str, list[dict[str, Any]] | None]:
        """(dòng file, byte, tiêu đề, công thức lấy số) của file thẻ, đọc theo đúng quyền `GET /files/{id}/content`."""
        try:
            row, content = FileServices(self.services).content(caller, file_id)
        except (Denied, NotFound):
            raise NotFound(file_id) from None  # không đọc được = như không tồn tại (không lộ file của người khác)
        # Spec 084: file `.widget.html` lưu trước khi đổi tên vẫn ghim được.
        if not is_artifact_file_name(str(row["name"])) or row.get("origin") != "agent":
            raise _invalid("not_an_artifact_file", "Chỉ ghim được artifact agent dựng (file .artifact.html của tool "
                                                   "artifact_render).")
        header, html = parse_artifact_header(content.decode("utf-8", errors="replace"))
        problem = artifact_html_problem(html)
        if problem:
            raise _invalid("artifact_html_invalid", problem)
        title = str((header or {}).get("title") or "").strip() or artifact_stem(str(row["name"]))
        return row, content, title[:MAX_TITLE_CHARS], self._header_sources(row["org_id"], header)

    def _current_template(self, conn: Connection, org: str) -> Template:
        pin = current_pin(conn, org)
        if pin is None:
            raise TemplateNotConfigured(org)
        return load_template(conn, org, pin.version)

    def _header_sources(self, org: str, header: dict[str, Any] | None) -> list[dict[str, Any]] | None:
        """`sources` ở dòng đầu file thẻ (Spec 068 §7.1) → công thức lưu ở `data_sources`; None = thẻ không có số liệu làm
        mới được. Kiểm lại với Template **hiện hành** (không tin dòng đầu): đúng schema, `agent_id` là agent của Template,
        `tool_id` bind cho agent đó, là tool đọc, không `result: file`. Sai → 422 `artifact_html_invalid`."""
        raw = (header or {}).get("sources")
        if not raw:
            return None
        if not isinstance(raw, list) or len(raw) > ARTIFACT_MAX_SOURCES:
            raise _invalid("artifact_html_invalid", f"sources: danh sách tối đa {ARTIFACT_MAX_SOURCES} nguồn")
        parsed: list[ArtifactSource] = []
        for index, item in enumerate(raw):
            try:
                parsed.append(ArtifactSource.model_validate(item))
            except ValidationError as exc:
                first = exc.errors()[0]
                where = ".".join(str(part) for part in first["loc"])
                raise _invalid("artifact_html_invalid", f"sources[{index}]: {where}: {first['msg']}") from None
        if len({source.key for source in parsed}) != len(parsed):
            raise _invalid("artifact_html_invalid", "sources: key khai trùng")
        with self.engine.connect() as conn:
            template = self._current_template(conn, org)
        for index, source in enumerate(parsed):
            problem = artifact_source_problem(template, source.agent_id, source.tool_id)
            if problem:
                raise _invalid("artifact_html_invalid", f"sources[{index}]: {problem}")
        return [source.model_dump(mode="json") for source in parsed]

    @staticmethod
    def _source(row: dict[str, Any], prompt: str | None) -> repo.VersionSource:
        return repo.VersionSource(kind="artifact_render", file_id=row["file_id"], conversation_id=row["conversation_id"],
                                  run_id=row.get("source_run_id"), agent_id=row.get("agent_id"),
                                  prompt=(prompt or None) and prompt[:1000])

    def create_artifact(self, caller: str, *, file_id: str, add_to_layout: bool = True, size: str = "m",
                      prompt: str | None = None) -> dict[str, Any]:
        """Version 1 từ file thẻ; ghim lại đúng file đó trả artifact đã có (không tạo trùng). `add_to_layout` chèn đầu bố
        cục trong cùng transaction."""
        context = self._context(caller, Action.PREFERENCE_WRITE,
                                payload={"operation": "artifact.create", "file_id": file_id})
        org, me = context.org_id, context.initiator_user_id
        row, content, title, data_sources = self._artifact_file(caller, file_id)
        default_blob_store().put(org, content)  # Spec 064: blob trước, dòng sau (dòng file cũ có thể chưa ra kho)
        with self.engine.begin() as conn:
            repo.lock_owner(conn, org, me)
            artifact_id = repo.find_by_source_file(conn, org, me, file_id)
            if artifact_id is None:
                if repo.count_active(conn, org, me) >= MAX_ARTIFACTS:
                    raise _invalid("too_many_artifacts",
                                   f"Tối đa {MAX_ARTIFACTS} artifact; xoá bớt artifact cũ trong thư viện.")
                artifact_id = repo.new_artifact_id()
                repo.insert_artifact(conn, org_id=org, owner_id=me, artifact_id=artifact_id)
                repo.insert_version(conn, org_id=org, artifact_id=artifact_id, version=1, title=title, sha256=row["sha256"],
                                    size_bytes=len(content), source=self._source(row, prompt), created_by=me,
                                    data_sources=data_sources)
                append_audit(conn, org_id=org, actor_id=me, event="artifact.created", resource_type="artifact",
                             resource_id=artifact_id, decision="allow", reason_code="artifact_render")
            layout = self._add_to_layout(conn, org, me, f"{USER_PREFIX}{artifact_id}", size) if add_to_layout else None
            artifact = repo.artifact_rows(conn, org, me, artifact_id=artifact_id)[0]
            if layout is None:
                revisions, _, templates = self._known_refs(conn, org, me)
                layout = _layout_view(*self._current_layout(conn, org, me, revisions, templates))
        return {"artifact": _user_view(artifact), "layout": layout}

    def add_version(self, caller: str, artifact_id: str, *, file_id: str, prompt: str | None = None) -> dict[str, Any]:
        """"Dựng lại": version mới từ file thẻ mới; version cũ giữ nguyên (bất biến)."""
        context = self._context(caller, Action.PREFERENCE_WRITE,
                                payload={"operation": "artifact.version", "artifact_id": artifact_id,
                                         "file_id": file_id})
        org, me = context.org_id, context.initiator_user_id
        with self.engine.connect() as conn:
            if not repo.artifact_rows(conn, org, me, artifact_id=artifact_id):
                raise NotFound(artifact_id)  # artifact của người khác / đã lưu trữ: như không tồn tại
        row, content, title, data_sources = self._artifact_file(caller, file_id)
        default_blob_store().put(org, content)
        with self.engine.begin() as conn:
            rows = repo.artifact_rows(conn, org, me, artifact_id=artifact_id, lock=True)
            if not rows:
                raise NotFound(artifact_id)
            current = rows[0]
            if current["source_file_id"] != file_id:
                if repo.version_count(conn, org, artifact_id) >= MAX_VERSIONS:
                    raise _invalid("too_many_versions", f"Mỗi artifact tối đa {MAX_VERSIONS} version.")
                version = current["current_version"] + 1
                repo.insert_version(conn, org_id=org, artifact_id=artifact_id, version=version, title=title,
                                    sha256=row["sha256"], size_bytes=len(content), source=self._source(row, prompt),
                                    created_by=me, data_sources=data_sources)
                repo.update_artifact(conn, org, artifact_id, current_version=version)
                append_audit(conn, org_id=org, actor_id=me, event="artifact.versioned", resource_type="artifact",
                             resource_id=artifact_id, decision="allow", reason_code=f"version_{version}")
            artifact = repo.artifact_rows(conn, org, me, artifact_id=artifact_id)[0]
        return {"artifact": _user_view(artifact)}

    def patch_artifact(self, caller: str, artifact_id: str, *, title: str | None = None,
                     archived: bool | None = None) -> dict[str, Any]:
        """Đổi tên hiển thị / lưu trữ (xoá mềm, gỡ khỏi bố cục) / khôi phục."""
        context = self._context(caller, Action.PREFERENCE_WRITE,
                                payload={"operation": "artifact.patch", "artifact_id": artifact_id, "title": title,
                                         "archived": archived})
        org, me = context.org_id, context.initiator_user_id
        with self.engine.begin() as conn:
            repo.lock_owner(conn, org, me)
            rows = repo.artifact_rows(conn, org, me, artifact_id=artifact_id, include_archived=True, lock=True)
            if not rows:
                raise NotFound(artifact_id)
            row = rows[0]
            changes: dict[str, Any] = {}
            if title is not None and title.strip() != (row["custom_title"] or ""):
                changes["title"] = title.strip()[:MAX_TITLE_CHARS]
            ref = f"{USER_PREFIX}{artifact_id}"
            if archived is True and row["archived_at"] is None:
                changes["archived_at"] = datetime.now(UTC)
                self._remove_from_layout(conn, org, me, ref)
                append_audit(conn, org_id=org, actor_id=me, event="artifact.archived", resource_type="artifact",
                             resource_id=artifact_id, decision="allow", reason_code="archived")
            elif archived is False and row["archived_at"] is not None:
                if repo.count_active(conn, org, me) >= MAX_ARTIFACTS:
                    raise _invalid("too_many_artifacts",
                                   f"Tối đa {MAX_ARTIFACTS} artifact; xoá bớt artifact cũ trong thư viện.")
                changes["archived_at"] = None
                append_audit(conn, org_id=org, actor_id=me, event="artifact.restored", resource_type="artifact",
                             resource_id=artifact_id, decision="allow", reason_code="restored")
            if changes:
                repo.update_artifact(conn, org, artifact_id, **changes)
            artifact = repo.artifact_rows(conn, org, me, artifact_id=artifact_id, include_archived=True)[0]
        return {"artifact": _user_view(artifact)}

    # --- Trạng thái thẻ ---

    def save_state(self, caller: str, ref: str, *, state: Any, artifact_version: str,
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
                fresh = row is not None and row["artifact_version"] == revision
                return {"state": row["state"] if fresh else None, "version": version,
                        "artifact_version": row["artifact_version"] if fresh else None}

            if artifact_version != revision:
                raise WorkspaceConflict("artifact_version_conflict", "Thẻ đã được dựng lại; tải lại workspace.", current())
            if expected_version != version:
                raise WorkspaceConflict("version_conflict", "Trạng thái thẻ đã được sửa ở nơi khác.", current())
            saved = repo.save_state(conn, org, me, ref, state=state, artifact_version=revision, current_version=version)
            if saved is None:
                fresh = repo.load_state(conn, org, me, ref)
                raise WorkspaceConflict("version_conflict", "Trạng thái thẻ đã được sửa ở nơi khác.", {
                    "state": fresh["state"] if fresh and fresh["artifact_version"] == revision else None,
                    "version": fresh["version"] if fresh else 0,
                    "artifact_version": fresh["artifact_version"] if fresh and fresh["artifact_version"] == revision else None})
        return {"state": state, "version": saved, "artifact_version": revision}

    # --- Số liệu làm mới được (Spec 068 §7) ---

    def _card(self, conn: Connection, org: str, me: str, ref: str) -> _Card:
        """Artifact viewer thấy được (như route content); ref khác (kể cả widget platform) → NotFound."""
        if ref.startswith(USER_PREFIX):
            rows = repo.artifact_rows(conn, org, me, artifact_id=ref.removeprefix(USER_PREFIX))
            if rows:
                row = rows[0]
                return _Card(ref=ref, kind="user", title=row["custom_title"] or row["version_title"],
                             revision=str(row["current_version"]), html_sha256=row["html_sha256"],
                             agent_id=row["agent_id"],
                             sources=tuple(ArtifactSource.model_validate(item) for item in row["data_sources"] or []))
        elif ref.startswith(TEMPLATE_PREFIX):
            artifact = self._template_artifacts(conn, org, me).get(ref)
            if artifact is not None:
                return _Card(ref=ref, kind="template", title=artifact.title, revision=artifact.file.sha256,
                             html_sha256=artifact.file.sha256, agent_id=None, sources=artifact.sources)
        raise NotFound(ref)

    @staticmethod
    def _data_view(data: dict[str, Any] | None, fetched_at: datetime | str | None,
                   errors: list[dict[str, Any]]) -> dict[str, Any]:
        """`data_as_of` (UTC) chỉ có khi có số; header sai dạng mốc → không có mốc."""
        stamp = fetched_at if isinstance(fetched_at, datetime) else _parse_stamp(fetched_at)
        return {"data": data, "data_as_of": stamp.astimezone(UTC) if stamp is not None and data else None,
                "errors": errors}

    def _header_data(self, org: str, card: _Card) -> dict[str, Any]:
        """Số đầu của thẻ cá nhân ở dòng đầu file (`data`, `data_as_of`, lúc `artifact_render` chạy); thẻ Template và thẻ
        không có nguồn → không có số."""
        if card.kind != "user" or not card.sources:
            return self._data_view(None, None, [])
        try:
            header, _ = parse_artifact_header(default_blob_store().get(org, card.html_sha256).decode("utf-8", errors="replace"))
        except BlobNotFound:
            return self._data_view(None, None, [])
        data = (header or {}).get("data")
        stamp = (header or {}).get("data_as_of")
        return self._data_view(data if isinstance(data, dict) and data else None,
                               stamp if isinstance(stamp, str) else None, [])

    def data(self, caller: str, ref: str) -> dict[str, Any]:
        """Snapshot số liệu mới nhất của viewer cho thẻ; chưa có (hoặc của version cũ của thẻ) → số đầu ở header (thẻ cá
        nhân) hoặc `data: null` (thẻ Template, chờ lần làm mới đầu). Thẻ không thấy được → NotFound."""
        context = self._context(caller, Action.PREFERENCE_READ)
        org, me = context.org_id, context.initiator_user_id
        with self.engine.connect() as conn:
            card = self._card(conn, org, me, ref)
            snapshot = repo.load_data(conn, org, me, ref) if card.sources else None
        if snapshot is not None and snapshot["artifact_version"] == card.revision:
            return self._data_view(snapshot["data"], snapshot["fetched_at"], snapshot["errors"])
        return self._header_data(org, card)

    @staticmethod
    def _claim_refresh(key: tuple[str, str, str]) -> None:
        """Giữ chỗ lần làm mới (cùng người xem + thẻ): còn trong thời gian chờ → `RefreshTooSoon`. Giữ cả lúc lần trước còn
        đang chạy (bấm dồn) và sau lần mọi nguồn lỗi."""
        now = time.monotonic()
        with _RECENT_LOCK:
            for stale in [item for item, at in _RECENT_REFRESH.items() if now - at >= REFRESH_COOLDOWN_SECONDS]:
                del _RECENT_REFRESH[stale]
            last = _RECENT_REFRESH.get(key)
            if last is not None:
                raise RefreshTooSoon(max(1, math.ceil(REFRESH_COOLDOWN_SECONDS - (now - last))))
            _RECENT_REFRESH[key] = now

    def refresh(self, caller: str, ref: str) -> dict[str, Any]:
        """"Làm mới": gọi lại tool của từng nguồn theo quyền của viewer rồi lưu snapshot (xem docstring module).

        404 thẻ không thấy được; 422 `artifact_not_refreshable` thẻ không có nguồn; 429 `refresh_too_soon` bấm dồn trong 5
        giây. Mọi nguồn lỗi vẫn trả kết quả (kèm `errors` và số của snapshot trước). Audit `artifact.refreshed`
        (ref, số nguồn ok/lỗi — không có số liệu)."""
        context = self._context(caller, Action.PREFERENCE_WRITE,
                                payload={"operation": "artifact.refresh", "ref": ref})
        org, me = context.org_id, context.initiator_user_id
        with self.engine.connect() as conn:
            card = self._card(conn, org, me, ref)
            if not card.sources:
                raise ApiError(422, "artifact_not_refreshable", "Thẻ này không có nguồn số liệu để làm mới.")
            previous = repo.load_data(conn, org, me, ref)
            template = self._current_template(conn, org)
        if previous is not None and previous["artifact_version"] != card.revision:
            previous = None  # thẻ đã dựng lại: snapshot cũ bỏ
        if previous is not None and float(previous["age_seconds"]) < REFRESH_COOLDOWN_SECONDS:
            raise RefreshTooSoon(max(1, math.ceil(REFRESH_COOLDOWN_SECONDS - float(previous["age_seconds"]))))
        self._claim_refresh((org, me, ref))
        # Chưa có snapshot: số đầu ở header (thẻ cá nhân) là "số trước" — nguồn lỗi không làm mất số mà thẻ đang hiện.
        initial = self._header_data(org, card) if previous is None else None
        if card.kind == "user" and not card.agent_id:
            # Thẻ không ghi agent dựng thì không tính được scope (người xem ∩ agent dựng ∩ agent nguồn): không làm mới.
            fresh, errors = {}, [{"key": source.key, "code": "source_unavailable",
                                  "message": "Thẻ không ghi agent dựng nên không làm mới được."} for source in card.sources]
        else:
            fresh, errors = ArtifactRefresher(self.services).refresh(
                context, title=card.title, card_agent=card.agent_id, sources=card.sources, template=template)
        keys = {source.key for source in card.sources}
        # Nguồn lỗi giữ số của snapshot trước (cùng version thẻ); khoá không còn trong `sources` bỏ.
        before = (previous or {}).get("data") if previous is not None else (initial or {}).get("data")
        merged = {key: value for key, value in (before or {}).items() if key in keys} | fresh
        # Mốc của số: bây giờ nếu có nguồn mới; mọi nguồn lỗi thì giữ mốc của số cũ (không dán nhãn "mới" lên số cũ).
        kept = None
        if not fresh:
            kept = previous["fetched_at"] if previous is not None else _parse_stamp((initial or {}).get("data_as_of"))
        with self.engine.begin() as conn:
            stamp = repo.save_data(conn, org, me, ref, artifact_version=card.revision, data=merged, errors=errors,
                                   fetched_at=kept)
            append_audit(conn, org_id=org, actor_id=me, event="artifact.refreshed", resource_type="artifact",
                         resource_id=ref, decision="allow", reason_code=f"ok_{len(fresh)}_error_{len(errors)}")
        return self._data_view(merged, stamp, errors)
