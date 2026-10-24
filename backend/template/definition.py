"""Định nghĩa Template và bản dựng cho một org (Spec 087 §2–§5).

Định nghĩa (thư mục `templates/<name>/`, `template_defs.content`) là nội dung Template định dạng 3: không có `org_id`,
khai `slots`, resource của chính org viết `org:self`, giá trị riêng của nơi dùng viết `slot:NAME`. Bản dựng
(`template_versions.content`) là đúng nội dung Template hiện nay (định dạng 2, có `org_id`): runtime không đổi cách đọc.

- `render_content`: định nghĩa + org + giá trị slot → nội dung bản dựng. Thiếu slot bắt buộc → `slot_missing`, giá trị
  sai kiểu hoặc slot lạ → `slot_invalid`.
- `definition_from_rendered`: bản dựng → định nghĩa (đường sửa Template, §5): bỏ `org_id`, `org:<org_id>` → `org:self`,
  giá trị slot ở chỗ được dùng slot → `slot:NAME`. `render_content` của kết quả trả lại đúng bản dựng.
- Thư mục và export đi qua bản dựng thử (`probe_values`, org `PROBE_ORG`): mỗi slot một giá trị giả đúng kiểu, duy nhất,
  nên model và validate hiện có kiểm được định nghĩa, rồi đổi giá trị giả về `slot:NAME`.

Chỗ được dùng `slot:NAME` (`SLOT_POSITIONS`): phạm vi connector của agent, phạm vi mặc định (`default_scopes`, Spec
047), `folder_id`/`file_ids` của nguồn corpus, `allowed_folders` của tool binding. Khai trực tiếp `env:NAME` vẫn hợp lệ.
"""

import copy
import re
from collections.abc import Callable, Iterator, Mapping
from typing import Any

from pydantic import ValidationError

from domain.canonical import content_digest
from template.connectors import DRIVE_REF_PATTERN
from template.errors import Issue, TemplateError, field_path, pydantic_issues
from template.model import DEFINITION_FORMAT_VERSION, FORMAT_VERSION, Slot

SLOT_PREFIX = "slot:"
ORG_SELF = "org:self"
# Org của bản dựng thử: slug hợp lệ không trùng org thật nào (org thật không bắt đầu bằng `cai-`).
PROBE_ORG = "cai-org-self"
_PROBE_PREFIX = "cai-slot-"
_DRIVE_REF = re.compile(DRIVE_REF_PATTERN)
_ORG_REF = re.compile(r"^org:([a-z0-9][a-z0-9_-]{0,62})$")
MAX_TEXT_SLOT = 500

_DRIVE = frozenset({"drive_folder", "drive_file"})
# (đường dẫn trong nội dung, kiểu slot nhận). `int` = chỉ số danh sách, `str` = khóa bất kỳ, tuple = một trong các khóa.
SLOT_POSITIONS: tuple[tuple[tuple[Any, ...], frozenset[str]], ...] = (
    (("agents", int, "connector_scopes", str, ("read", "write"), int), _DRIVE),
    (("default_scopes", str, ("read", "write"), int), _DRIVE),
    (("corpora", int, "source", "params", "folder_id"), frozenset({"drive_folder"})),
    (("corpora", int, "source", "params", "file_ids", int), frozenset({"drive_file"})),
    (("tools", int, "params", "allowed_folders", int), frozenset({"drive_folder"})),
)
_DROP = object()


class SlotError(TemplateError):
    """Giá trị slot không dựng được (Spec 087): `code` là `slot_missing` hoặc `slot_invalid`."""

    def __init__(self, code: str, issues: list[Issue]) -> None:
        self.code = code
        super().__init__(issues)


def _matches(path: tuple[Any, ...], pattern: tuple[Any, ...]) -> bool:
    if len(path) != len(pattern):
        return False
    for part, want in zip(path, pattern):
        if want is int or want is str:
            if not isinstance(part, want) or isinstance(part, bool):
                return False
        elif isinstance(want, tuple):
            if part not in want:
                return False
        elif part != want:
            return False
    return True


def slot_kinds(path: tuple[Any, ...]) -> frozenset[str] | None:
    """Kiểu slot mà đường dẫn này nhận; None = chỗ này không được dùng slot."""
    for pattern, kinds in SLOT_POSITIONS:
        if _matches(path, pattern):
            return kinds
    return None


def _map_strings(value: Any, fn: Callable[[tuple[Any, ...], str], Any], path: tuple[Any, ...] = ()) -> Any:
    """Đổi mọi chuỗi (không đổi khóa) qua `fn(path, s)`; phần tử danh sách mà `fn` trả `_DROP` bị bỏ."""
    if isinstance(value, dict):
        return {key: _map_strings(item, fn, (*path, key)) for key, item in value.items()}
    if isinstance(value, list):
        mapped = [_map_strings(item, fn, (*path, index)) for index, item in enumerate(value)]
        return [item for item in mapped if item is not _DROP]
    if isinstance(value, str):
        return fn(path, value)
    return value


def _strings(value: Any, path: tuple[Any, ...] = ()) -> Iterator[tuple[tuple[Any, ...], str]]:
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(item, (*path, key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _strings(item, (*path, index))
    elif isinstance(value, str):
        yield path, value


def parse_slots(raw: Any) -> dict[str, Slot]:
    return {name: Slot.model_validate(spec) for name, spec in (raw or {}).items()}


def probe_values(slots: Mapping[str, Slot]) -> dict[str, str]:
    """Giá trị giả đúng kiểu, duy nhất cho mỗi slot (id Drive hợp lệ) để dựng thử định nghĩa."""
    return {name: f"{_PROBE_PREFIX}{name}" for name in slots}


def _issue_file(path: tuple[Any, ...], content: Mapping[str, Any]) -> str:
    """File của thư mục Template chứa đường dẫn này (để lỗi chỉ đúng file như loader)."""
    if path and path[0] == "agents" and len(path) > 1 and isinstance(path[1], int):
        agents = content.get("agents") or []
        member = agents[path[1]].get("member_id") if path[1] < len(agents) and isinstance(agents[path[1]], dict) else None
        return f"agents/{member}.yaml" if member else "agents"
    if path and path[0] in ("roles", "corpora", "tools", "triggers", "effects", "rooms"):
        return f"{path[0]}.yaml"
    if path and path[0] == "rules":
        return "rules.yaml"
    return "template.yaml"


def _relative(path: tuple[Any, ...]) -> str:
    """Đường dẫn trường trong file (bỏ phần chọn file: `agents[i]` → trong file agent)."""
    if path and path[0] == "agents" and len(path) > 1 and isinstance(path[1], int):
        return field_path(path[2:])
    return field_path(path)


def definition_issues(content: Mapping[str, Any]) -> list[Issue]:
    """Kiểm `slot:` và `org:` của định nghĩa: slot đã khai, đúng chỗ, đúng kiểu; không khai org cụ thể."""
    try:
        slots = parse_slots(content.get("slots"))
    except ValidationError as exc:
        return pydantic_issues("template.yaml", exc, ("slots",))
    issues = []
    for path, value in _strings(content):
        if path and path[0] == "slots":
            continue
        if value.startswith(SLOT_PREFIX):
            name = value.removeprefix(SLOT_PREFIX)
            kinds = slot_kinds(path)
            slot = slots.get(name)
            if kinds is None:
                message = ("chỉ dùng slot ở phạm vi connector của agent, default_scopes, folder_id/file_ids của "
                           "corpus, allowed_folders của tool")
            elif slot is None:
                message = f"slot '{name}' chưa khai trong template.yaml (slots)"
            elif slot.type not in kinds:
                message = f"slot '{name}' kiểu {slot.type}, chỗ này nhận {', '.join(sorted(kinds))}"
            elif not isinstance(path[-1], int) and not slot.required:
                message = f"slot '{name}' tùy chọn; chỗ nhận một giá trị chỉ dùng slot bắt buộc"
            else:
                continue
            issues.append(Issue(_issue_file(path, content), _relative(path), message))
            continue
        match = _ORG_REF.match(value)
        if match and match.group(1) != "self":
            issues.append(Issue(_issue_file(path, content), _relative(path),
                                f"định nghĩa không khai org cụ thể; dùng {ORG_SELF}"))
    return issues


def slot_value_issues(slots: Mapping[str, Slot], values: Mapping[str, Any]) -> tuple[str, list[Issue]] | None:
    """Kiểm giá trị slot của một org; None = hợp lệ, ngược lại (mã lỗi, lỗi)."""
    invalid = []
    for name, value in values.items():
        slot = slots.get(name)
        if slot is None:
            invalid.append(Issue("slots", name, "Template không khai slot này"))
        elif not isinstance(value, str) or not value:
            invalid.append(Issue("slots", name, "giá trị phải là chuỗi khác rỗng"))
        elif slot.type in _DRIVE and not _DRIVE_REF.match(value):
            invalid.append(Issue("slots", name, "cần id Drive (chữ, số, - và _) hoặc env:NAME"))
        elif slot.type == "text" and len(value) > MAX_TEXT_SLOT:
            invalid.append(Issue("slots", name, f"tối đa {MAX_TEXT_SLOT} ký tự"))
    if invalid:
        return "slot_invalid", invalid
    missing = [Issue("slots", name, "slot bắt buộc chưa điền") for name, slot in slots.items()
               if slot.required and name not in values]
    return ("slot_missing", missing) if missing else None


def render_content(definition: Mapping[str, Any], org_id: str, slot_values: Mapping[str, str]) -> dict[str, Any]:
    """Định nghĩa → nội dung bản dựng của `org_id` (định dạng 2). Chỉ thay giá trị, không validate Template."""
    slots = parse_slots(definition.get("slots"))
    problem = slot_value_issues(slots, slot_values)
    if problem is not None:
        raise SlotError(*problem)
    org_ref = f"org:{org_id}"

    def fill(path: tuple[Any, ...], value: str) -> Any:
        if value == ORG_SELF:
            return org_ref
        if value.startswith(SLOT_PREFIX) and slot_kinds(path) is not None:
            name = value.removeprefix(SLOT_PREFIX)
            if name in slot_values:
                return slot_values[name]
            return _DROP  # slot tùy chọn chưa điền: chỉ ở chỗ danh sách (definition_issues đã kiểm)
        return value

    body = {key: item for key, item in definition.items() if key not in ("slots", "format_version")}
    rendered = _map_strings(copy.deepcopy(body), fill)
    return {"format_version": FORMAT_VERSION, "org_id": org_id, **rendered}


def definition_from_rendered(content: Mapping[str, Any], *, slots: Mapping[str, Slot] | None = None,
                             slot_values: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Bản dựng → định nghĩa (Spec 087 §5). Giá trị ở chỗ được dùng slot mà trùng giá trị một slot của org thì thành
    `slot:NAME` (trùng nhiều slot: lấy tên đầu theo thứ tự chữ). Slot tùy chọn org chưa điền không khôi phục được:
    caller chặn trước (`unfilled_slots`)."""
    slots = dict(slots or {})
    values = dict(slot_values or {})
    org_ref = f"org:{content['org_id']}"
    by_value: dict[str, list[str]] = {}
    for name in sorted(values):
        by_value.setdefault(values[name], []).append(name)

    def unfill(path: tuple[Any, ...], value: str) -> str:
        if value == org_ref:
            return ORG_SELF
        kinds = slot_kinds(path)
        if kinds is not None:
            for name in by_value.get(value, ()):
                if slots[name].type in kinds:
                    return f"{SLOT_PREFIX}{name}"
        return value

    body = {key: item for key, item in content.items() if key not in ("org_id", "format_version")}
    definition = {"format_version": DEFINITION_FORMAT_VERSION, **_map_strings(copy.deepcopy(body), unfill)}
    if slots:
        definition["slots"] = {name: slot.model_dump(mode="json") for name, slot in sorted(slots.items())}
    return definition


def unfilled_slots(definition: Mapping[str, Any], slot_values: Mapping[str, str]) -> list[str]:
    """Slot định nghĩa dùng mà org chưa điền (chỉ slot tùy chọn mới có thể thiếu)."""
    used = {value.removeprefix(SLOT_PREFIX) for path, value in _strings(definition)
            if value.startswith(SLOT_PREFIX) and slot_kinds(path) is not None}
    return sorted(used - set(slot_values))


def fill_probes(data: Any, slots: Mapping[str, Slot], label: str) -> tuple[Any, list[Issue]]:
    """Dữ liệu YAML của một file định nghĩa → dữ liệu dựng thử: `slot:NAME` → giá trị giả, `org:self` → org dựng thử.

    Slot chưa khai và `org:<org cụ thể>` thành lỗi (chỗ dùng slot kiểm sau, trên nội dung đầy đủ)."""
    probes = probe_values(slots)
    issues: list[Issue] = []

    def fill(path: tuple[Any, ...], value: str) -> str:
        if value == ORG_SELF:
            return f"org:{PROBE_ORG}"
        if value.startswith(SLOT_PREFIX):
            name = value.removeprefix(SLOT_PREFIX)
            if name in probes:
                return probes[name]
            issues.append(Issue(label, field_path(path), f"slot '{name}' chưa khai trong template.yaml (slots)"))
            return value
        match = _ORG_REF.match(value)
        if match and match.group(1) != "self":
            issues.append(Issue(label, field_path(path), f"định nghĩa không khai org cụ thể; dùng {ORG_SELF}"))
        return value

    return _map_strings(data, fill), issues


def unprobe(data: Any, slots: Mapping[str, Slot]) -> Any:
    """Dữ liệu của bản dựng thử → dữ liệu định nghĩa: giá trị giả → `slot:NAME`, org dựng thử → `org:self`."""
    reverse = {probe: f"{SLOT_PREFIX}{name}" for name, probe in probe_values(slots).items()}
    reverse[f"org:{PROBE_ORG}"] = ORG_SELF
    return _map_strings(copy.deepcopy(data), lambda path, value: reverse.get(value, value))


def definition_from_probe(content: Mapping[str, Any], slots: Mapping[str, Slot]) -> dict[str, Any]:
    """Nội dung bản dựng thử (org `PROBE_ORG`, giá trị giả) → định nghĩa: đổi đúng giá trị giả về `slot:NAME`."""
    body = {key: item for key, item in content.items() if key not in ("org_id", "format_version")}
    definition = {"format_version": DEFINITION_FORMAT_VERSION, **unprobe(body, slots)}
    if slots:
        definition["slots"] = {name: slot.model_dump(mode="json") for name, slot in sorted(slots.items())}
    return definition


def definition_digest(definition: Mapping[str, Any]) -> str:
    return content_digest(dict(definition))
