"""Dựng dashboard HTML cho skill `building-dashboards` (chạy trong sandbox_run; chỉ thư viện chuẩn).

Agent chỉ dựng spec JSON từ số liệu tool; script kiểm schema, nhúng spec vào khung cố định `assets/dashboard.html` (một
khối `<script type="application/json" id="cai-dashboard-data">`) và ghi `/work/<tên>.html`. Agent không viết HTML/JS
(Spec 067 §1–2): dữ liệu chỉ vào trang qua khối JSON, `<` được escape thành `\\u003c` để chuỗi dữ liệu không đóng được
thẻ script. Schema: xem SKILL.md.

Dùng:
    import sys; sys.path.insert(0, "/work/skills/building-dashboards/scripts")
    from build_dashboard import build
    path = build(spec)          # /work/dashboard-doi-xe_<YYYY-MM-DD>.html (ngày của data_as_of)
"""

from __future__ import annotations

import json
import math
import numbers
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

__all__ = ["build", "validate", "render", "default_name", "MAX_HTML_BYTES"]

ASSET = Path(__file__).resolve().parent.parent / "assets" / "dashboard.html"
DATA_BLOCK = '<script type="application/json" id="cai-dashboard-data"></script>'
NAME_PREFIX = "dashboard-doi-xe"
# Web chỉ hiện inline file HTML ≤ 2 MB (Spec 067 §1); lớn hơn thì người xem chỉ thấy thẻ tải xuống.
MAX_HTML_BYTES = 2 * 1024 * 1024
LIMITS = {"kpis": 12, "charts": 8, "tables": 6, "series": 8, "points": 400, "rows": 2000, "columns": 20}
CHART_TYPES = ("line", "bar")
COLUMN_TYPES = ("text", "number", "percent")
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def _fail(path: str, message: str) -> None:
    raise ValueError(f"spec.{path}: {message}")


def _text(value: Any, path: str, *, required: bool = True, limit: int = 300) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        _fail(path, "phải là chuỗi không rỗng")
    if len(value) > limit:
        _fail(path, f"dài {len(value)} ký tự, tối đa {limit}")
    return value.strip()


def _number(value: Any, path: str, *, nullable: bool = False) -> int | float | None:
    """Số hữu hạn (nhận cả kiểu số của numpy/pandas). `nullable`: None/NaN → None (ô trống, điểm thiếu)."""
    if value is None and nullable:
        return None
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        _fail(path, f"phải là số, nhận {type(value).__name__} {value!r}")
    if isinstance(value, numbers.Integral):
        return int(value)
    number = float(value)
    if math.isnan(number) and nullable:
        return None
    if not math.isfinite(number):
        _fail(path, "NaN/vô cực không hợp lệ; số thiếu ghi null")
    return number


def _as_text(value: Any) -> Any:
    """Số (kể cả numpy) → chuỗi; NaN (ô trống của pandas) → None; kiểu khác giữ nguyên để báo lỗi."""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        return value
    if isinstance(value, numbers.Integral):
        return str(int(value))
    return None if math.isnan(float(value)) else str(float(value))


def _decimals(value: Any, path: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 4:
        _fail(path, "decimals phải là số nguyên 0–4")
    return value


def _list(value: Any, path: str, limit: int, *, required: bool = False) -> list:
    if value is None and not required:
        return []
    if not isinstance(value, list):
        _fail(path, "phải là danh sách")
    if required and not value:
        _fail(path, "không được rỗng")
    if len(value) > limit:
        _fail(path, f"có {len(value)} mục, tối đa {limit}")
    return value


def _object(value: Any, path: str, allowed: set[str], required: set[str]) -> dict:
    if not isinstance(value, dict):
        _fail(path, "phải là object")
    unknown = sorted(set(value) - allowed)
    if unknown:
        _fail(path, f"trường không có trong schema: {', '.join(unknown)} (được dùng: {', '.join(sorted(allowed))})")
    missing = sorted(required - set(value))
    if missing:
        _fail(path, f"thiếu trường bắt buộc: {', '.join(missing)}")
    return value


def _thresholds(value: Any, path: str) -> dict | None:
    if value is None:
        return None
    item = _object(value, path, {"good", "warn", "higher_is_better"}, {"good", "warn"})
    higher = item.get("higher_is_better", True)
    if not isinstance(higher, bool):
        _fail(f"{path}.higher_is_better", "phải là true/false")
    good, warn = _number(item["good"], f"{path}.good"), _number(item["warn"], f"{path}.warn")
    if (higher and good < warn) or (not higher and good > warn):
        rule = "good ≥ warn" if higher else "good ≤ warn"
        _fail(path, f"higher_is_better={str(higher).lower()} cần {rule} (nhận good={good}, warn={warn})")
    return {"good": good, "warn": warn, "higher_is_better": higher}


def _parse_as_of(value: Any) -> tuple[str, date]:
    """`data_as_of` ISO (`2026-10-12` hoặc `2026-10-12T06:00:00+07:00`) → chữ hiển thị + ngày (giữ giờ như ghi)."""
    text = _text(value, "data_as_of", limit=40)
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        _fail("data_as_of", f"phải là ngày/giờ ISO, vd 2026-10-12T06:00:00+07:00 (nhận {text!r})")
    if len(text) <= 10:
        return f"ngày {moment:%d/%m/%Y}", moment.date()
    return f"{moment:%H:%M} ngày {moment:%d/%m/%Y}", moment.date()


def _kpi(value: Any, path: str) -> dict:
    item = _object(value, path, {"label", "value", "unit", "decimals", "compare", "thresholds", "higher_is_better",
                                 "note"}, {"label", "value"})
    thresholds = _thresholds(item.get("thresholds"), f"{path}.thresholds")
    # Chiều tốt của ▲▼ so sánh: theo thresholds nếu có, không thì `higher_is_better` (mặc định true).
    higher = item.get("higher_is_better", thresholds["higher_is_better"] if thresholds else True)
    if not isinstance(higher, bool):
        _fail(f"{path}.higher_is_better", "phải là true/false")
    if thresholds and higher != thresholds["higher_is_better"]:
        _fail(f"{path}.higher_is_better", "khác thresholds.higher_is_better")
    out = {"label": _text(item["label"], f"{path}.label", limit=80), "value": _number(item["value"], f"{path}.value"),
           "unit": _text(item.get("unit"), f"{path}.unit", required=False, limit=20),
           "decimals": _decimals(item.get("decimals"), f"{path}.decimals"), "thresholds": thresholds,
           "higher_is_better": higher,
           "note": _text(item.get("note"), f"{path}.note", required=False, limit=160), "compare": None}
    if item.get("compare") is not None:
        compare = _object(item["compare"], f"{path}.compare", {"value", "label"}, {"value", "label"})
        out["compare"] = {"value": _number(compare["value"], f"{path}.compare.value"),
                          "label": _text(compare["label"], f"{path}.compare.label", limit=60)}
    return out


def _chart(value: Any, path: str) -> dict:
    item = _object(value, path, {"title", "type", "labels", "series", "x_label", "y_label", "unit"},
                   {"title", "type", "labels", "series"})
    if item["type"] not in CHART_TYPES:
        _fail(f"{path}.type", f"chỉ nhận {' hoặc '.join(CHART_TYPES)} (nhận {item['type']!r})")
    labels = _list(item["labels"], f"{path}.labels", LIMITS["points"], required=True)
    labels = [_text(_as_text(label), f"{path}.labels[{i}]", limit=60) for i, label in enumerate(labels)]
    series = []
    for i, raw in enumerate(_list(item["series"], f"{path}.series", LIMITS["series"], required=True)):
        entry = _object(raw, f"{path}.series[{i}]", {"name", "values"}, {"name", "values"})
        values = _list(entry["values"], f"{path}.series[{i}].values", LIMITS["points"], required=True)
        if len(values) != len(labels):
            _fail(f"{path}.series[{i}].values", f"có {len(values)} giá trị, cần đúng {len(labels)} (bằng số labels)")
        series.append({"name": _text(entry["name"], f"{path}.series[{i}].name", limit=60),
                       "values": [_number(v, f"{path}.series[{i}].values[{j}]", nullable=True)
                                  for j, v in enumerate(values)]})
    return {"title": _text(item["title"], f"{path}.title", limit=120), "type": item["type"], "labels": labels,
            "series": series, "x_label": _text(item.get("x_label"), f"{path}.x_label", required=False, limit=60),
            "y_label": _text(item.get("y_label"), f"{path}.y_label", required=False, limit=60),
            "unit": _text(item.get("unit"), f"{path}.unit", required=False, limit=20)}


def _column(value: Any, path: str) -> dict:
    if isinstance(value, str):
        value = {"label": value}
    item = _object(value, path, {"label", "type", "decimals", "unit", "thresholds"}, {"label"})
    kind = item.get("type", "text")
    if kind not in COLUMN_TYPES:
        _fail(f"{path}.type", f"chỉ nhận {', '.join(COLUMN_TYPES)} (nhận {kind!r})")
    thresholds = _thresholds(item.get("thresholds"), f"{path}.thresholds")
    if thresholds and kind == "text":
        _fail(f"{path}.thresholds", "chỉ cột number/percent mới tô màu theo ngưỡng")
    return {"label": _text(item["label"], f"{path}.label", limit=60), "type": kind,
            "decimals": _decimals(item.get("decimals"), f"{path}.decimals"),
            "unit": _text(item.get("unit"), f"{path}.unit", required=False, limit=20), "thresholds": thresholds}


def _table(value: Any, path: str) -> dict:
    item = _object(value, path, {"title", "columns", "rows", "note"}, {"title", "columns", "rows"})
    columns = [_column(c, f"{path}.columns[{i}]")
               for i, c in enumerate(_list(item["columns"], f"{path}.columns", LIMITS["columns"], required=True))]
    rows = []
    for i, raw in enumerate(_list(item["rows"], f"{path}.rows", LIMITS["rows"])):
        if not isinstance(raw, (list, tuple)) or len(raw) != len(columns):
            _fail(f"{path}.rows[{i}]", f"phải là danh sách đúng {len(columns)} ô theo thứ tự columns")
        row = []
        for j, (cell, column) in enumerate(zip(raw, columns)):
            cell_path = f"{path}.rows[{i}][{j}]"
            if column["type"] == "text":
                if isinstance(cell, bool) or (cell is not None and not isinstance(cell, (str, numbers.Real))):
                    _fail(cell_path, f"cột {column['label']!r} là text, nhận {type(cell).__name__}")
                row.append(_as_text(cell))
            else:
                row.append(_number(cell, cell_path, nullable=True))
        rows.append(row)
    return {"title": _text(item["title"], f"{path}.title", limit=120), "columns": columns, "rows": rows,
            "note": _text(item.get("note"), f"{path}.note", required=False, limit=200)}


def validate(spec: Any) -> dict:
    """Kiểm schema; trả spec đã chuẩn hóa (số kiểu numpy → int/float, NaN ô bảng/điểm biểu đồ → null). Lỗi → ValueError
    nêu đúng đường dẫn trường (vd `spec.kpis[1].thresholds: …`)."""
    item = _object(spec, "(gốc)", {"title", "subtitle", "data_as_of", "kpis", "charts", "tables", "sources"},
                   {"title", "data_as_of", "sources"})
    as_of_text, _ = _parse_as_of(item["data_as_of"])
    kpis = [_kpi(k, f"kpis[{i}]") for i, k in enumerate(_list(item.get("kpis"), "kpis", LIMITS["kpis"]))]
    charts = [_chart(c, f"charts[{i}]") for i, c in enumerate(_list(item.get("charts"), "charts", LIMITS["charts"]))]
    tables = [_table(t, f"tables[{i}]") for i, t in enumerate(_list(item.get("tables"), "tables", LIMITS["tables"]))]
    if not (kpis or charts or tables):
        _fail("(gốc)", "cần ít nhất một trong kpis, charts, tables")
    sources = [_text(s, f"sources[{i}]", limit=200)
               for i, s in enumerate(_list(item["sources"], "sources", 30, required=True))]
    return {"title": _text(item["title"], "title", limit=120),
            "subtitle": _text(item.get("subtitle"), "subtitle", required=False, limit=200),
            "data_as_of": item["data_as_of"].strip(), "data_as_of_text": as_of_text,
            "kpis": kpis, "charts": charts, "tables": tables, "sources": sources}


def render(spec: Any) -> str:
    """HTML hoàn chỉnh: khung cố định + spec đã kiểm trong khối JSON (`<` → `\\u003c`, không đóng được thẻ script)."""
    return _render(validate(spec))


def _render(clean: dict) -> str:
    payload = json.dumps(clean, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    template = ASSET.read_text(encoding="utf-8")
    if template.count(DATA_BLOCK) != 1:
        raise RuntimeError(f"khung {ASSET.name} phải có đúng một khối {DATA_BLOCK}")
    block = DATA_BLOCK.replace("></script>", f">{payload}</script>")
    return template.replace(DATA_BLOCK, block)


def default_name(spec: dict) -> str:
    """`dashboard-doi-xe_<YYYY-MM-DD>` theo ngày của data_as_of."""
    _, day = _parse_as_of(spec.get("data_as_of") if isinstance(spec, dict) else None)
    return f"{NAME_PREFIX}_{day.isoformat()}"


def build(spec: dict, name: str | None = None, *, directory: str = "/work") -> str:
    """Kiểm spec, ghi `<directory>/<name>.html`, in tóm tắt một dòng; trả đường dẫn. `name` ASCII không đuôi (mặc định
    `dashboard-doi-xe_<ngày data_as_of>`)."""
    clean = validate(spec)
    html = _render(clean)
    size = len(html.encode("utf-8"))
    if size > MAX_HTML_BYTES:
        raise ValueError(f"dashboard {size} byte vượt {MAX_HTML_BYTES} byte (web chỉ hiện inline file ≤ 2 MB): "
                         "bớt dòng bảng hoặc điểm biểu đồ")
    stem = name if name is not None else default_name(spec)
    stem = stem[:-5] if stem.lower().endswith(".html") else stem
    if not _SAFE_NAME.match(stem) or len(stem) > 120:
        raise ValueError(f"name {name!r}: chỉ chữ ASCII, số, '.', '_', '-' (vd {NAME_PREFIX}_2026-10-12)")
    path = Path(directory) / f"{stem}.html"
    path.write_text(html, encoding="utf-8")
    rows = sum(len(table["rows"]) for table in clean["tables"])
    print(f"Đã ghi {path.as_posix()} ({size} byte): {len(clean['kpis'])} KPI, {len(clean['charts'])} biểu đồ, "
          f"{len(clean['tables'])} bảng ({rows} dòng), {len(clean['sources'])} nguồn; mốc dữ liệu "
          f"{clean['data_as_of_text']}")
    return path.as_posix()
