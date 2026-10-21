"""Nguồn của câu trả lời dạng cây hai cấp cho người đọc (sửa đổi Spec 050, Project Lead duyệt 04/10/2026).

Trước đây câu trả lời của agent điều phối liệt kê phẳng mọi nguồn của agent con (tra cứu schema, mọi lần export, mọi phép
tính) không tiêu đề, và báo cáo của con không phải một nguồn. Module này dựng **phần hiển thị** của từng nguồn lúc run kết
thúc (`complete`, nơi có đủ args lời gọi và metadata kết quả), lưu cùng SourceRef trong `runs.output.source_views` →
`messages.source_refs`. Chỉ thêm field; SourceRef, quyền, citation và view gửi model không đổi.

- `source_kind`: `document` (corpus, file đính kèm, memory), `data` (kết quả tool dữ liệu, số liệu), `lookup` (tool khai
  `kind: lookup` — tra cứu cấu trúc, không phải bằng chứng; web ẩn), `calculation` (sandbox), `agent_report` (báo cáo của
  agent con, `report:<assignment_id>`).
- `title`: tên đọc được, không bao giờ chứa ID của platform. Dữ liệu: tên tool/bảng theo Template (`ToolBinding.source`)
  + giá trị phạm vi của lời gọi + mốc dữ liệu kết quả trả; tài liệu: tên corpus (+ mục khi chỉ đọc một mục); phép tính:
  "Phép tính trên <tiêu đề đầu vào>"; báo cáo: "Báo cáo của <tên agent>". Không dựng được → None (web dùng nhãn chung).
- `derived_from`: source_id mà nguồn này dựa trên — phép tính → nguồn tạo file đầu vào (`sandbox_locator_inputs`); báo
  cáo → nguồn con đã cite (trước), rồi nguồn khác của con không nằm dưới một phép tính (lineage kiểm quyền giữ đủ, không
  nổi lên cấp đầu).
- Danh sách phẳng = nguồn run tự dẫn + một báo cáo cho mỗi agent con đã làm + mọi nguồn với tới qua `derived_from`. Web
  dựng cây: cấp đầu = ref không nằm trong `derived_from` của ref nào.

Từ ngữ của kịch bản (tên tool/bảng) nằm ở Template; chữ chung ("Phép tính trên", "Báo cáo của") ở catalog thông báo.
"""

import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from domain.sources import (
    REPORT_PROVIDER,
    parse_file_source_id,
    parse_mcp_source_id,
    parse_memory_source_id,
    report_source_id,
    sandbox_locator_inputs,
)
from harness.runtime.messages import platform_message

TITLE_MAX_CHARS = 120
VALUE_MAX_CHARS = 40
MAX_SCOPE_VALUES = 6
SEPARATOR = " · "
AS_OF_KEYS = ("data_as_of", "as_of")
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?)?(Z|[+-]\d{2}:?\d{2})?$")


@dataclass(frozen=True)
class ToolDisplay:
    """Cách hiện nguồn của một tool (từ `ToolBinding.source` của Template)."""

    kind: str = "data"
    title: str | None = None
    name_arg: str | None = None
    value_titles: Mapping[str, str] = field(default_factory=dict)
    scope_args: tuple[str, ...] = ()


@dataclass(frozen=True)
class SourceCatalog:
    """Tên đọc được theo Template version run đã pin: tool, corpus (theo `corpus_id`), agent; `file_name(file_id)` tra
    tên file đính kèm hội thoại (None = không tra)."""

    tools: Mapping[str, ToolDisplay] = field(default_factory=dict)
    corpora: Mapping[str, str] = field(default_factory=dict)
    agents: Mapping[str, str] = field(default_factory=dict)
    file_name: Callable[[str], str | None] | None = None


def catalog_from_template(template: Any, *, connector_names: Mapping[str, str] | None = None,
                          file_name: Callable[[str], str | None] | None = None) -> SourceCatalog:
    """Catalog từ Template: tool theo `source` (thiếu → mệnh đề đầu của `description`, rồi tên mục danh mục connector
    `connector_names[connector_id]` của binding `server_ref: directory:<id>`), corpus theo mệnh đề đầu của `description`,
    agent theo `display_name`."""
    from harness.runtime.access_needs import readable_title

    tools: dict[str, ToolDisplay] = {}
    for tool in getattr(template, "tools", ()):
        display = getattr(tool, "source", None)
        server_ref = str((getattr(tool, "params", None) or {}).get("server_ref") or "")
        fallback = readable_title(tool.description) or (connector_names or {}).get(server_ref.removeprefix("directory:"))
        if display is None:
            tools[tool.tool_id] = ToolDisplay(title=fallback)
        else:
            tools[tool.tool_id] = ToolDisplay(kind=display.kind, title=display.title or fallback,
                                              name_arg=display.name_arg, value_titles=dict(display.value_titles),
                                              scope_args=tuple(display.scope_args))
    corpora = {corpus.corpus_id: title for corpus in getattr(template, "corpora", ())
               if (title := readable_title(corpus.description))}
    agents = {agent.member_id: agent.display_name for agent in getattr(template, "agents", ())}
    return SourceCatalog(tools=tools, corpora=corpora, agents=agents, file_name=file_name)


# --- Định dạng ---


def _cut(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def format_moment(value: str) -> str | None:
    """Mốc ISO → "HH:MM DD/MM/YYYY" (giờ như nguồn ghi, không đổi múi giờ) hoặc "DD/MM/YYYY"; không phải mốc → None."""
    text = value.strip()
    if not _ISO.match(text):
        return None
    try:
        if len(text) == 10:
            return date.fromisoformat(text).strftime("%d/%m/%Y")
        moment = datetime.fromisoformat(text.replace(" ", "T", 1).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment.strftime("%H:%M %d/%m/%Y")


def _leaves(value: Any) -> list[Any]:
    """Giá trị lá (scalar) của một arg: dict → giá trị, list → phần tử, chuỗi JSON object/array → giải rồi lấy lá."""
    if isinstance(value, str):
        stripped = value.strip()
        if stripped[:1] in "{[":
            try:
                return _leaves(json.loads(stripped))
            except ValueError:
                pass
        return [stripped] if stripped else []
    if isinstance(value, Mapping):
        return [leaf for item in value.values() for leaf in _leaves(item)]
    if isinstance(value, (list, tuple)):
        return [leaf for item in value for leaf in _leaves(item)]
    if value is None:
        return []
    return [value]


def _value_text(value: Any, titles: Mapping[str, str]) -> str:
    if isinstance(value, bool):
        text = "có" if value else "không"
    else:
        text = str(value)
    mapped = _mapped(text, titles)
    if mapped:
        return mapped
    return format_moment(text) or _cut(text, VALUE_MAX_CHARS)


def _mapped(text: str, titles: Mapping[str, str]) -> str | None:
    return titles.get(text) or (titles.get(text.rsplit(".", 1)[-1]) if "." in text else None)


def result_as_of(excerpts: Iterable[str]) -> str | None:
    """Mốc dữ liệu kết quả tool tự khai (`data_as_of`/`as_of`, ở gốc JSON hoặc trong `meta`), đã định dạng."""
    for excerpt in excerpts:
        try:
            data = json.loads(excerpt)
        except (TypeError, ValueError):
            continue
        for scope in (data, data.get("meta") if isinstance(data, dict) else None):
            if not isinstance(scope, dict):
                continue
            for key in AS_OF_KEYS:
                value = scope.get(key)
                if isinstance(value, str) and value.strip():
                    return format_moment(value) or _cut(value, VALUE_MAX_CHARS)
    return None


def data_title(display: ToolDisplay, args: Mapping[str, Any] | None, excerpts: Iterable[str] = ()) -> str | None:
    """Tiêu đề nguồn dữ liệu/tra cứu: tên bảng (`name_arg` → `value_titles`) hoặc `title`, các giá trị phạm vi, mốc dữ
    liệu. Không có tên → None (không in ID tool)."""
    args = args or {}
    lead = None
    if display.name_arg and isinstance(args.get(display.name_arg), str):
        lead = _mapped(args[display.name_arg].strip(), display.value_titles)
    lead = lead or display.title
    if not lead:
        return None
    parts = [lead]
    for name in display.scope_args:
        for leaf in _leaves(args.get(name)):
            text = _value_text(leaf, display.value_titles)
            if text and text not in parts and len(parts) <= MAX_SCOPE_VALUES:
                parts.append(text)
    as_of = result_as_of(excerpts)
    if as_of and as_of not in parts:
        parts.append(as_of)
    return _cut(SEPARATOR.join(parts), TITLE_MAX_CHARS)


# --- Dựng danh sách ---


@dataclass
class _Origin:
    """Dữ liệu dựng phần hiển thị của một nguồn: lời gọi tool đã trả nó, trích đoạn và vị trí đoạn trong kết quả."""

    tool_id: str | None = None
    args: Mapping[str, Any] | None = None
    excerpts: list[str] = field(default_factory=list)
    passages: list[str] = field(default_factory=list)


def _dump(value: Any) -> Any:
    return value.model_dump(mode="json") if hasattr(value, "model_dump") else value


def _index(results: Any, refs: dict[str, dict[str, Any]], origins: dict[str, _Origin],
           order: list[str] | None = None) -> None:
    """Gom SourceRef (theo source_id, thứ tự gặp đầu tiên) và nguồn gốc từ một nhánh kết quả (`ChildResult` hoặc kết quả
    của chính run)."""

    def add(ref: Any, origin: _Origin | None = None) -> None:
        ref = _dump(ref)
        if not isinstance(ref, dict) or "source_id" not in ref:
            return
        source_id = ref["source_id"]
        refs.setdefault(source_id, dict(ref))
        if order is not None and source_id not in order:
            order.append(source_id)
        current = origins.setdefault(source_id, _Origin())
        if origin is not None:
            if current.tool_id is None and origin.tool_id is not None:
                current.tool_id, current.args = origin.tool_id, origin.args
            current.excerpts += [item for item in origin.excerpts if item not in current.excerpts]
            current.passages += [item for item in origin.passages if item not in current.passages]

    for metrics in getattr(results, "metrics_results", []) or []:
        for ref in _dump(metrics).get("source_refs", []):
            add(ref)
    for knowledge in getattr(results, "knowledge_results", []) or []:
        for item in _dump(knowledge).get("evidence", []):
            add(item["source_ref"], _Origin(passages=[item.get("passage_locator") or ""]))
    for tool in getattr(results, "tool_results", []) or []:
        dumped = _dump(tool)
        for item in dumped.get("evidence", []):
            add(item["source_ref"], _Origin(tool_id=dumped.get("tool_id"), args=dumped.get("args"),
                                            excerpts=[item.get("excerpt") or ""]))
    for ref in getattr(results, "history_sources", []) or []:
        add(ref)


def _section(passages: Sequence[str]) -> str | None:
    """Mục của tài liệu khi run chỉ đọc đúng một mục (`<tài liệu> > <mục>`)."""
    sections = {item.rsplit(" > ", 1)[-1].strip() for item in passages if " > " in item}
    return sections.pop() if len(sections) == 1 else None


def _calc_inputs(ref: Mapping[str, Any], known: Mapping[str, Any]) -> list[str]:
    return [item for item in dict.fromkeys(sandbox_locator_inputs(ref.get("locator"))) if item in known]


class _Builder:
    def __init__(self, catalog: SourceCatalog, refs: dict[str, dict[str, Any]], origins: dict[str, _Origin]) -> None:
        self.catalog, self.refs, self.origins = catalog, refs, origins
        self.views: dict[str, dict[str, Any]] = {}
        self._titles: dict[str, str | None] = {}

    def kind(self, ref: Mapping[str, Any]) -> str:
        provider, source_id = ref.get("provider"), str(ref.get("source_id", ""))
        if provider == "sandbox":
            return "calculation"
        if provider == "mcp":
            tool_id = self._tool_id(source_id)
            return self.catalog.tools.get(tool_id or "", ToolDisplay()).kind
        if provider in {"file", "memory", "computer"} or source_id in self.catalog.corpora:
            return "document"  # Spec 170: trang web agent đọc trong máy tính của nó
        return "data"

    def _tool_id(self, source_id: str) -> str | None:
        origin = self.origins.get(source_id)
        if origin is not None and origin.tool_id:
            return origin.tool_id
        parsed = parse_mcp_source_id(source_id)
        return parsed[0] if parsed else None

    def title(self, source_id: str, seen: frozenset[str] = frozenset()) -> str | None:
        if source_id in self._titles:
            return self._titles[source_id]
        ref = self.refs.get(source_id) or {}
        origin = self.origins.get(source_id) or _Origin()
        provider = ref.get("provider")
        title: str | None = None
        if provider == "sandbox":
            inputs = [self.title(item, seen | {source_id}) for item in _calc_inputs(ref, self.refs)
                      if item not in seen and item != source_id]
            names = list(dict.fromkeys(item for item in inputs if item))
            title = (platform_message("source.title.calculation_on", inputs=", ".join(names)) if names
                     else platform_message("source.title.calculation"))
        elif provider == "mcp":
            display = self.catalog.tools.get(self._tool_id(source_id) or "", ToolDisplay())
            title = data_title(display, origin.args, origin.excerpts)
        elif provider == "file":
            file_id = parse_file_source_id(source_id)
            name = self.catalog.file_name(file_id) if file_id and self.catalog.file_name else None
            title = name or None
        elif provider == "memory":
            parsed = parse_memory_source_id(source_id)
            title = platform_message("source.title.memory", path=parsed[0]) if parsed else None
        elif provider == "computer":
            # Spec 170: tiêu đề trang (hoặc cửa sổ) lúc agent đọc; `citation_ref` do platform ghi, không do model.
            title = str(ref.get("citation_ref") or "").strip() or None
        elif source_id in self.catalog.corpora:
            title = self.catalog.corpora[source_id]
            section = _section(origin.passages)
            if section:
                title = f"{title}{SEPARATOR}{section}"
        else:
            display = self.catalog.tools.get(source_id)
            title = display.title if display is not None else None
        title = _cut(title, TITLE_MAX_CHARS) if title else None
        self._titles[source_id] = title
        return title

    def view(self, source_id: str) -> dict[str, Any]:
        """Phần hiển thị của một nguồn dữ liệu (và các nguồn nó dựa trên, đệ quy)."""
        if source_id in self.views:
            return self.views[source_id]
        ref = self.refs[source_id]
        derived = _calc_inputs(ref, self.refs) if ref.get("provider") == "sandbox" else []
        derived = [item for item in derived if item != source_id]
        entry = {**ref, "title": self.title(source_id), "source_kind": self.kind(ref), "derived_from": derived}
        self.views[source_id] = entry
        for item in derived:
            self.view(item)
        return entry

    def reachable(self, ids: Iterable[str]) -> set[str]:
        """Nguồn nằm dưới một phép tính trong `ids` (đầu vào, đệ quy)."""
        out: set[str] = set()
        stack = [item for item in ids if item in self.refs]
        visited: set[str] = set()
        while stack:
            current = stack.pop()
            if current in visited:
                continue
            visited.add(current)
            ref = self.refs[current]
            if ref.get("provider") == "sandbox":
                for item in _calc_inputs(ref, self.refs):
                    if item != current:
                        out.add(item)
                        stack.append(item)
        return out


def report_view(*, assignment_id: str, agent_id: str, child_run_id: str | None, title: str, summary: str | None,
                derived_from: Sequence[str], message_id: str | None) -> dict[str, Any]:
    """Nút "báo cáo của agent con": SourceRef hình thức (`provider = "agent"`, `source_id = report:<assignment>`) — không
    cấp quyền gì, không cite được bởi model, không vào history."""
    import hashlib

    source_id = report_source_id(assignment_id)
    return {
        "source_id": source_id, "connection_ref": "platform", "provider": REPORT_PROVIDER,
        "locator": message_id or source_id, "source_version": child_run_id or assignment_id,
        "content_hash": hashlib.sha256((summary or "").encode("utf-8")).hexdigest(), "citation_ref": source_id,
        "synthetic": False, "access_ref": f"assignment:{assignment_id}",
        "title": title, "source_kind": "agent_report", "derived_from": list(derived_from),
        "agent_id": agent_id, "assignment_id": assignment_id, "message_id": message_id,
    }


def build_source_views(*, own: Any, children: Sequence[Any], top_refs: Sequence[Any], catalog: SourceCatalog,
                       extra_refs: Iterable[Any] = ()) -> list[dict[str, Any]]:
    """Danh sách phẳng nguồn hiển thị của message kết quả của một run.

    - `own`: kết quả tool/truy xuất/số liệu của chính run (`ChildResult` "self"); `children`: kết quả các nhánh con
      (`ChildResult`, đã gồm evidence của cả cây con); `top_refs`: SourceRef run tự dẫn (khai trong output + cite trong
      report), theo thứ tự; `extra_refs`: SourceRef khác có thể được dẫn (nguồn history).
    - Nguồn tự dẫn thuộc cây của một con → nằm dưới báo cáo của con đó, không ở cấp đầu.
    """
    from persistence.message_kinds import final_message_id

    refs: dict[str, dict[str, Any]] = {}
    origins: dict[str, _Origin] = {}
    _index(own, refs, origins)
    lineages: list[tuple[Any, list[str]]] = []
    for child in children:
        if getattr(child, "assignee_kind", "agent") != "agent":
            continue
        lineage: list[str] = []
        _index(child, refs, origins, lineage)
        if getattr(child, "status", None) == "succeeded" or lineage:
            lineages.append((child, lineage))
    for ref in [*top_refs, *extra_refs]:
        dumped = _dump(ref)
        if isinstance(dumped, dict) and "source_id" in dumped:
            refs.setdefault(dumped["source_id"], dict(dumped))
            origins.setdefault(dumped["source_id"], _Origin())
    builder = _Builder(catalog, refs, origins)
    in_children = {item for _, lineage in lineages for item in lineage}
    top: list[str] = []
    for ref in top_refs:
        source_id = _dump(ref).get("source_id")
        if source_id and source_id in refs and source_id not in in_children and source_id not in top:
            top.append(source_id)
    out: dict[str, dict[str, Any]] = {}
    for source_id in top:
        out[source_id] = builder.view(source_id)
    reports: list[dict[str, Any]] = []
    for child, lineage in lineages:
        members = set(lineage)
        cited = [item for item in dict.fromkeys(getattr(child, "citations", []) or []) if item in members]
        rest = [item for item in lineage if item not in cited]
        below = builder.reachable([*cited, *rest])
        derived = [*cited, *(item for item in rest if item not in below)]
        name = catalog.agents.get(child.agent_id)
        title = (platform_message("source.title.report", agent=name) if name
                 else platform_message("source.title.report_unnamed"))
        message_id = (final_message_id(child.child_run_id)
                      if child.child_run_id and getattr(child, "status", None) == "succeeded" else None)
        reports.append(report_view(assignment_id=child.assignment_id, agent_id=child.agent_id,
                                   child_run_id=child.child_run_id, title=_cut(title, TITLE_MAX_CHARS),
                                   summary=getattr(child, "summary", None), derived_from=derived,
                                   message_id=message_id))
        for item in derived:
            builder.view(item)
    for report in reports:
        out[report["source_id"]] = report
    for source_id, entry in builder.views.items():
        out.setdefault(source_id, entry)
    return list(out.values())


def fill_view_defaults(refs: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Message không có `source_views` (đề xuất, chờ quyền; output ghi trước thay đổi): loại theo provider, `derived_from`
    của phép tính theo locator; không tiêu đề (không có args/Template ở đây)."""
    known = {ref.get("source_id"): ref for ref in refs}
    out = []
    for ref in refs:
        if "source_kind" in ref:
            out.append(ref)
            continue
        provider = ref.get("provider")
        kind = ("calculation" if provider == "sandbox" else "data" if provider == "mcp"
                else "document" if provider in {"file", "memory", "computer"} else None)
        derived = [item for item in _calc_inputs(ref, known) if item != ref.get("source_id")] if provider == "sandbox" else []
        out.append({**ref, "title": None, "source_kind": kind, "derived_from": derived})
    return out
