"""Đơn vị connector của policy role (Spec 069).

Role khai mức `none` / `read` / `write` trên từng **đơn vị**: một dịch vụ Google (namespace tên tool, quy ước Spec 063;
kể cả tool tài khoản cá nhân `personal_<namespace>_…`) hoặc một mục danh mục connector (`server_ref`) với tool MCP khác.
Tool built-in không có đơn vị và không chịu policy role. Module chỉ đọc binding đã parse; không import model để tránh
vòng import (`template.model` dùng `UNIT_PATTERN`).
"""

from collections.abc import Iterable, Mapping
from typing import Any, Literal

ConnectorLevel = Literal["none", "read", "write"]
LEVELS: tuple[ConnectorLevel, ...] = ("none", "read", "write")
_RANK = {"none": 0, "read": 1, "write": 2}

# Dịch vụ Google đã biết: tên hiển thị và thứ tự cột của ma trận. Namespace Google khác vẫn là đơn vị riêng.
GOOGLE_PRODUCTS: dict[str, str] = {
    "drive": "Google Drive", "sheets": "Google Sheets", "docs": "Google Docs", "slides": "Google Slides",
    "forms": "Google Forms", "calendar": "Google Calendar", "gmail": "Gmail", "meet": "Google Meet",
    "chat": "Google Chat", "tasks": "Google Tasks", "contacts": "Google Contacts", "keep": "Google Keep",
    "ads": "Google Ads", "analytics": "Google Analytics", "youtube": "YouTube", "searchconsole": "Google Search Console",
}
# Tool của connector Google marketing (Spec 134) có tiền tố nhiều đoạn: gom về một namespace (namespace không có `_`).
_MULTIPART_NAMESPACES = {"google_ads": "ads", "google_analytics": "analytics", "search_console": "searchconsole"}
GOOGLE_PREFIX = "google:"
UNIT_PATTERN = r"^(google:[a-z][a-z0-9]{0,30}|env:[A-Z][A-Z0-9_]*|directory:[a-z][a-z0-9-]{0,62})$"
_WRITE_TIERS = frozenset({"W", "X"})


def _namespace(name: str) -> str:
    bare = name.removeprefix("personal_")
    for prefix, namespace in _MULTIPART_NAMESPACES.items():
        if bare.startswith(prefix + "_"):
            return namespace
    return bare.split("_", 1)[0]


def unit_of(tool_id: str, params: Mapping[str, Any]) -> str:
    """Đơn vị của một tool `mcp`: `google:<namespace>` hoặc `server_ref`."""
    remote = str(params.get("remote_tool") or "")
    server_ref = str(params.get("server_ref") or "")
    for name in (tool_id, remote):
        if name and _namespace(name) in GOOGLE_PRODUCTS:
            return GOOGLE_PREFIX + _namespace(name)
    if "google" in server_ref.lower():
        namespace = _namespace(remote or tool_id)
        if namespace:
            return GOOGLE_PREFIX + namespace
    return server_ref


def binding_unit(binding: Any) -> str | None:
    """Đơn vị của binding; None với tool không phải `mcp` (built-in, metrics…)."""
    if binding.connector != "mcp":
        return None
    return unit_of(binding.tool_id, binding.params) or None


def required_level(params: Mapping[str, Any]) -> ConnectorLevel:
    """Mức role cần để dùng tool: R/RX → `read`, W/X (chỉ qua effect `kind: tool`) → `write`."""
    return "write" if params.get("risk_tier") in _WRITE_TIERS else "read"


def template_units(bindings: Iterable[Any]) -> dict[str, list[Any]]:
    """Đơn vị → binding `mcp` thuộc đơn vị đó (theo thứ tự khai trong `tools.yaml`)."""
    units: dict[str, list[Any]] = {}
    for binding in bindings:
        unit = binding_unit(binding)
        if unit is not None:
            units.setdefault(unit, []).append(binding)
    return units


def unit_label(unit: str) -> str:
    """Tên hiển thị của đơn vị: tên dịch vụ Google, hoặc id mục danh mục (bỏ tiền tố `directory:`/`env:`)."""
    if unit.startswith(GOOGLE_PREFIX):
        namespace = unit[len(GOOGLE_PREFIX):]
        return GOOGLE_PRODUCTS.get(namespace, f"Google {namespace.capitalize()}")
    return unit.split(":", 1)[1] if ":" in unit else unit


def unit_order(unit: str) -> tuple[int, str]:
    """Khóa sắp xếp cột: dịch vụ Google đã biết theo GOOGLE_PRODUCTS, Google khác theo tên, rồi connector khác."""
    if unit.startswith(GOOGLE_PREFIX):
        namespace = unit[len(GOOGLE_PREFIX):]
        known = list(GOOGLE_PRODUCTS)
        return (known.index(namespace), "") if namespace in known else (len(known), unit_label(unit))
    return (len(GOOGLE_PRODUCTS) + 1, unit_label(unit))


def effective_level(role_levels: Iterable[Mapping[str, str]], unit: str) -> ConnectorLevel | None:
    """Mức của người giữ các role trên đơn vị = hợp các role. None = không giới hạn (có role chưa khai đơn vị này,
    hoặc người không giữ role nào — D1 Spec 069)."""
    best: ConnectorLevel | None = None
    seen = False
    for levels in role_levels:
        seen = True
        level = levels.get(unit)
        if level is None:
            return None
        if best is None or _RANK[level] > _RANK[best]:
            best = level  # type: ignore[assignment]
    return best if seen else None


def permits(level: ConnectorLevel | None, needed: ConnectorLevel) -> bool:
    """Mức `level` (None = không giới hạn) có đủ cho `needed` không."""
    return level is None or _RANK[level] >= _RANK[needed]
