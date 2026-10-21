"""Kế hoạch ghi Google Sheets/Drive dùng chung cho tool ghi và bản xem trước (Spec 023, Spec 032 §3).

Mỗi tool ghi dựng một `WritePlan` từ đối số: đọc trạng thái hiện tại, tính **diff theo ô** (trước → sau), cảnh báo và lý
do chặn (ví dụ `formula_protected`), rồi `apply()` mới ghi. `sheets_preview_write` (chỉ đọc) trả `plan.preview()` để
cAI lưu vào proposal và hiện trên thẻ duyệt; tool ghi thật gọi `plan.run()` (chặn → lỗi, không ghi gì). Cùng một
planner cho cả hai đường nên bản xem trước khớp đúng việc sẽ ghi (trừ khi Sheet bị người khác sửa giữa hai lúc).

Không ghi đè ô có công thức trừ khi đối số khai `allow_formula_overwrite: true` (ghi đè giá trị, xóa dòng). Kết quả ghi
kèm dữ liệu hoàn tác (`previous_values`, `previous_formats`, `previous_note`, `deleted_rows`, gợi ý `undo`).
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from google_backend import SHEET_MIME, BackendError, check_file_id
from sheet_layout import Cell, a1, a1_range, column_index, column_letters, display_value, parse_bounded, parse_cell

# Trần (hằng số, đề xuất khởi điểm, Spec 023/032): giữ payload người duyệt đọc được.
MAX_VALUES_CHARS = 20_000
MAX_APPEND_ROWS = 100
MAX_WRITE_CELLS = 1000
MAX_UPDATE_CELLS = 200
MAX_CELL_CHARS = 1000
MAX_INSERT_ROWS = 100
MAX_DELETE_ROWS = 100
MAX_FORMAT_CELLS = 1000
MAX_NOTE_CHARS = 1000
MAX_PREVIEW_CHANGES = 200
MAX_NUMBER_FORMAT_CHARS = 50
_BOUNDED_CELLS = re.compile(r"^([A-Za-z]{1,3}[1-9][0-9]{0,6})(?::([A-Za-z]{1,3}[1-9][0-9]{0,6}))?$")
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_COLUMN = re.compile(r"^[A-Za-z]{1,3}$")
DELETED = "(dòng bị xóa)"
NEW_ROW = "(dòng mới)"


def parse_grid(text: str, *, max_rows: int, max_cells: int, name: str = "values") -> list[list[Any]]:
    """Chuỗi JSON mảng hai chiều → lưới; ô là string/number/boolean/null. Vượt trần hoặc sai dạng → `invalid_argument`."""
    try:
        grid = json.loads(text)
    except ValueError:
        raise BackendError("invalid_argument", f"{name} phải là chuỗi JSON mảng hai chiều, ví dụ [[\"a\", 1]]") from None
    if not isinstance(grid, list) or not grid or not all(isinstance(row, list) and row for row in grid):
        raise BackendError("invalid_argument", f"{name} phải là mảng các dòng, mỗi dòng là mảng ô không rỗng")
    if len(grid) > max_rows:
        raise BackendError("invalid_argument", f"{name} có {len(grid)} dòng, tối đa {max_rows}")
    cells = sum(len(row) for row in grid)
    if cells > max_cells:
        raise BackendError("invalid_argument", f"{name} có {cells} ô, tối đa {max_cells}")
    for row in grid:
        for cell in row:
            if cell is not None and not isinstance(cell, (str, int, float, bool)):
                raise BackendError("invalid_argument", f"ô của {name} chỉ nhận string, number, boolean hoặc null")
            if isinstance(cell, str) and len(cell) > MAX_CELL_CHARS:
                raise BackendError("invalid_argument", f"một ô của {name} dài hơn {MAX_CELL_CHARS} ký tự")
    return grid


def bounded_range(a1_text: str, rows: list[list[Any]]) -> tuple[str, int, int]:
    """Range ghi đè phải có ô đầu/cuối cụ thể (`Sheet1!B2:D5`) hoặc một ô neo (`Sheet1!B2`, mở rộng theo `values`);
    `values` phải nằm trong range. Trả (range gửi Google, số dòng, số cột) của range."""
    title, bang, cells = a1_text.rpartition("!")
    match = _BOUNDED_CELLS.match(cells.strip())
    if match is None:
        raise BackendError("invalid_argument", "range ghi đè phải có ô cụ thể, ví dụ Sheet1!B2:D5 hoặc Sheet1!B2")
    start = match.group(1).upper()
    col0, row0 = column_index(re.sub(r"[0-9]", "", start)), int(re.sub(r"[A-Z]", "", start))
    width = max(len(row) for row in rows)
    if match.group(2) is None:
        end_col, end_row = col0 + width - 1, row0 + len(rows) - 1
    else:
        end = match.group(2).upper()
        end_col, end_row = column_index(re.sub(r"[0-9]", "", end)), int(re.sub(r"[A-Z]", "", end))
    n_rows, n_cols = end_row - row0 + 1, end_col - col0 + 1
    if n_rows < 1 or n_cols < 1:
        raise BackendError("invalid_argument", "range không đúng dạng A1 (ô cuối đứng trước ô đầu)")
    if n_rows * n_cols > MAX_UPDATE_CELLS:
        raise BackendError("invalid_argument", f"range ghi đè có {n_rows * n_cols} ô, tối đa {MAX_UPDATE_CELLS}")
    if len(rows) > n_rows or width > n_cols:
        raise BackendError("invalid_argument", f"values ({len(rows)} dòng × {width} cột) không nằm trong range "
                                               f"({n_rows} dòng × {n_cols} cột)")
    effective = f"{start}:{column_letters(end_col)}{end_row}"
    return (f"{title}{bang}{effective}" if bang else effective), n_rows, n_cols


def padded(grid: list[list[Any]], rows: int, cols: int) -> list[list[Any]]:
    """Lưới đúng kích thước range (Google bỏ ô trống cuối dòng/cuối bảng): khôi phục ghi cả ô trống."""
    return [[(grid[r][c] if r < len(grid) and c < len(grid[r]) else "") for c in range(cols)] for r in range(rows)]


def split_range(a1_text: str) -> tuple[str | None, str]:
    """`'Tuần 40'!B2:C3` → ("Tuần 40", "B2:C3"); không có tên sheet → (None, phần ô)."""
    title, bang, cells = a1_text.rpartition("!")
    if not bang:
        return None, a1_text.strip()
    title = title.strip()
    if len(title) >= 2 and title[0] == title[-1] == "'":
        title = title[1:-1].replace("''", "'")
    return title, cells.strip()


def quoted(title: str) -> str:
    return "'" + title.replace("'", "''") + "'"


def is_formula(value: Any) -> bool:
    return isinstance(value, str) and value.startswith("=")


def spreadsheet_meta(source: Any, spreadsheet_id: str) -> dict[str, Any]:
    meta = source.metadata(check_file_id(spreadsheet_id))
    if meta["mime_type"] != SHEET_MIME:
        raise BackendError("unsupported_file_type", f"file {meta['file_id']} không phải Google Sheets")
    return meta


def sheet_view(source: Any, file_id: str, title: str | None) -> dict[str, Any]:
    sheets = source.sheet_properties(file_id)
    if not sheets:
        raise BackendError("invalid_argument", "spreadsheet không có sheet nào")
    if title is None or not title.strip():
        return sheets[0]
    found = next((sheet for sheet in sheets if sheet["title"] == title), None)
    if found is None:
        raise BackendError("invalid_argument", f"không có sheet '{title}'")
    return found


@dataclass
class WritePlan:
    tool: str
    meta: dict[str, Any]
    sheet: str | None
    summary: str
    apply: Callable[[], dict[str, Any]]
    changes: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    blocked: BackendError | None = None
    target: str | None = None  # range/ô/dòng bị tác động (hiển thị)

    def preview(self) -> dict[str, Any]:
        shown = self.changes[:MAX_PREVIEW_CHANGES]
        return {"tool": self.tool, "spreadsheet_id": self.meta.get("file_id"), "name": self.meta.get("name"),
                "link": self.meta.get("link"), "modified_time": self.meta.get("modified_time"), "sheet": self.sheet,
                "target": self.target, "summary": self.summary, "changes": shown,
                "changes_total": len(self.changes), "changes_truncated": len(self.changes) > len(shown),
                "warnings": self.warnings,
                "blocked": None if self.blocked is None else {"code": self.blocked.code, "message": self.blocked.message}}

    def run(self) -> dict[str, Any]:
        if self.blocked is not None:
            raise self.blocked
        return self.apply()


def _base(meta: dict[str, Any]) -> dict[str, Any]:
    return {"spreadsheet_id": meta["file_id"], "name": meta["name"], "link": meta["link"]}


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _formula_block(cells: list[str], allow: bool) -> BackendError | None:
    if not cells or allow:
        return None
    listed = ", ".join(cells[:10]) + (" …" if len(cells) > 10 else "")
    return BackendError("formula_protected", f"ô {listed} đang có công thức; chỉ ghi đè/xóa khi khai "
                                             "allow_formula_overwrite: true")


# --- Planner theo tool ---


def plan_update_values(source: Any, spreadsheet_id: str, range_: str, values: str,
                       allow_formula_overwrite: bool = False) -> WritePlan:
    rows = parse_grid(values, max_rows=MAX_UPDATE_CELLS, max_cells=MAX_UPDATE_CELLS)
    effective, n_rows, n_cols = bounded_range(range_, rows)
    meta = spreadsheet_meta(source, spreadsheet_id)
    title, cells = split_range(effective)
    r0, c0 = parse_cell(cells.partition(":")[0])
    previous = padded(source.values(meta["file_id"], effective, formulas=True), n_rows, n_cols)
    shown = padded(source.values(meta["file_id"], effective), n_rows, n_cols)
    changes, formulas = [], []
    for i, row in enumerate(rows):
        for j, value in enumerate(row):
            before, raw = shown[i][j], previous[i][j]
            after = "" if value is None else value
            change = {"cell": a1(r0 + i, c0 + j), "before": _text(before), "after": _text(after)}
            if is_formula(raw):
                change["before_formula"] = raw
                formulas.append(change["cell"])
            if change["before"] != change["after"] or "before_formula" in change:
                changes.append(change)
    blocked = _formula_block(formulas, allow_formula_overwrite)
    warnings = ["Ghi đè ô có công thức (allow_formula_overwrite: true): công thức cũ mất, xem previous_values để "
                "khôi phục."] if formulas and allow_formula_overwrite else []

    def apply() -> dict[str, Any]:
        result = source.update_values(meta["file_id"], effective, rows)
        return {**_base(meta), "range": effective, **result, "previous_values": previous,
                "restore_hint": "gọi sheets_update_cells với range này, values = previous_values và "
                                "allow_formula_overwrite: true để khôi phục"}

    return WritePlan("sheets_update_cells", meta, title, f"Ghi đè {len(changes)} ô có thay đổi trong {effective}",
                     apply, changes, warnings, blocked, effective)


def plan_append_values(source: Any, spreadsheet_id: str, range_: str, values: str) -> WritePlan:
    rows = parse_grid(values, max_rows=MAX_APPEND_ROWS, max_cells=MAX_WRITE_CELLS)
    meta = spreadsheet_meta(source, spreadsheet_id)
    title, cells = split_range(range_)
    warnings = ["Vị trí dòng mới là ước lượng: Google tìm cuối bảng lúc ghi."]
    try:
        existing = source.values(meta["file_id"], range_)
    except BackendError as error:
        # Lỗi thật (quyền, sheet không có) do lời gọi ghi báo; bản xem trước chỉ mất vị trí dự kiến.
        existing = []
        warnings.append(f"Không đọc được bảng hiện tại ({error.code}).")
    start_ref = cells.partition(":")[0]
    try:
        col0 = column_index(re.sub(r"[0-9]", "", start_ref) or "A")
        row0 = int(re.sub(r"[A-Za-z]", "", start_ref) or "1") - 1
    except ValueError:
        col0, row0 = 0, 0
    first = row0 + len(existing)
    changes = [{"cell": a1(first + i, col0 + j), "before": "", "after": _text(value)}
               for i, row in enumerate(rows) for j, value in enumerate(row)]

    def apply() -> dict[str, Any]:
        return {**_base(meta), "range": range_, **source.append_values(meta["file_id"], range_, rows)}

    return WritePlan("sheets_append_rows", meta, title,
                     f"Thêm {len(rows)} dòng vào cuối bảng {range_} (dự kiến từ dòng {first + 1})", apply, changes,
                     warnings, None, range_)


def plan_insert_rows(source: Any, spreadsheet_id: str, sheet: str, before_row: int, count: int, values: str = "",
                     column: str = "A") -> WritePlan:
    if not 1 <= count <= MAX_INSERT_ROWS:
        raise BackendError("invalid_argument", f"count phải trong 1..{MAX_INSERT_ROWS}")
    if not _COLUMN.match(column.strip() or "A"):
        raise BackendError("invalid_argument", "column phải là chữ cột, ví dụ A")
    col0 = column_index(column.strip() or "A")
    rows = parse_grid(values, max_rows=MAX_INSERT_ROWS, max_cells=MAX_WRITE_CELLS) if values.strip() else None
    if rows is not None and len(rows) > count:
        raise BackendError("invalid_argument", f"values có {len(rows)} dòng, nhiều hơn count={count}")
    meta = spreadsheet_meta(source, spreadsheet_id)
    view = sheet_view(source, meta["file_id"], sheet)
    if not 1 <= before_row <= view["row_count"] + 1:
        raise BackendError("invalid_argument", f"before_row phải trong 1..{view['row_count'] + 1}")
    start = before_row - 1
    changes: list[dict[str, Any]] = [{"cell": f"{before_row}:{before_row + count - 1}", "kind": "insert_rows",
                                      "before": "", "after": f"chèn {count} dòng"}]
    changes += [{"cell": a1(start + i, col0 + j), "before": NEW_ROW, "after": _text(value)}
                for i, row in enumerate(rows or []) for j, value in enumerate(row)]
    target = f"{quoted(view['title'])}!{before_row}:{before_row + count - 1}"

    def apply() -> dict[str, Any]:
        result = source.insert_rows(meta["file_id"], view, start, count, rows, col0)
        return {**_base(meta), "sheet": view["title"], "inserted_range": target, **result,
                "undo": {"tool": "sheets_delete_rows", "args": {"spreadsheet_id": meta["file_id"], "sheet": view["title"],
                                                                "start_row": before_row, "count": count}}}

    return WritePlan("sheets_insert_rows", meta, view["title"],
                     f"Chèn {count} dòng trước dòng {before_row} của sheet '{view['title']}'", apply, changes,
                     [f"Dòng {before_row} trở xuống dịch xuống {count} dòng; công thức tham chiếu được Google tự dời."],
                     None, target)


def _rows_grid(source: Any, file_id: str, view: dict[str, Any], r0: int, r1: int):
    last = column_letters(max(view["column_count"], 1) - 1)
    return source.grid(file_id, view["title"], f"A{r0 + 1}:{last}{r1}")


def plan_delete_rows(source: Any, spreadsheet_id: str, sheet: str, start_row: int, count: int,
                     allow_formula_overwrite: bool = False) -> WritePlan:
    if not 1 <= count <= MAX_DELETE_ROWS:
        raise BackendError("invalid_argument", f"count phải trong 1..{MAX_DELETE_ROWS}")
    meta = spreadsheet_meta(source, spreadsheet_id)
    view = sheet_view(source, meta["file_id"], sheet)
    if not 1 <= start_row <= view["row_count"] or start_row + count - 1 > view["row_count"]:
        raise BackendError("invalid_argument", f"dòng {start_row}..{start_row + count - 1} nằm ngoài sheet "
                                               f"({view['row_count']} dòng)")
    r0, r1 = start_row - 1, start_row - 1 + count
    grid = _rows_grid(source, meta["file_id"], view, r0, r1)
    changes, formulas, deleted, notes, formats = [], [], [], {}, []
    for i, line in enumerate(grid.cells):
        values = []
        for j, cell in enumerate(line):
            ref = a1(grid.start_row + i, grid.start_col + j)
            raw = cell.formula or (cell.raw if cell.raw is not None else cell.value)
            values.append("" if raw is None else raw)
            if not cell.empty:
                change = {"cell": ref, "before": cell.text, "after": DELETED}
                if cell.formula:
                    change["before_formula"] = cell.formula
                    formulas.append(ref)
                changes.append(change)
            if cell.note:
                notes[ref] = cell.note
            if cell.styled or cell.number_format:
                formats.append({"cell": ref, **cell.format_view()})
        while values and values[-1] == "":
            values.pop()
        deleted.append({"row": grid.start_row + i + 1, "values": values})
    blocked = _formula_block(formulas, allow_formula_overwrite)
    warnings = [f"Dòng {r1 + 1} trở xuống dịch lên {count} dòng; vùng gộp cắt qua các dòng bị xóa sẽ co lại."]
    if grid.merges:
        warnings.append("Có ô gộp nằm trong/cắt qua các dòng bị xóa.")
    target = f"{quoted(view['title'])}!{start_row}:{start_row + count - 1}"

    def apply() -> dict[str, Any]:
        result = source.delete_rows(meta["file_id"], view, r0, count)
        width = max((len(item["values"]) for item in deleted), default=0)
        restore_values = [item["values"] + [""] * (width - len(item["values"])) for item in deleted]
        return {**_base(meta), "sheet": view["title"], "deleted_range": target, **result, "deleted_rows": deleted,
                "previous_notes": notes, "previous_formats": formats,
                "undo": {"tool": "sheets_insert_rows", "args": {
                    "spreadsheet_id": meta["file_id"], "sheet": view["title"], "before_row": start_row, "count": count,
                    "values": json.dumps(restore_values, ensure_ascii=False) if width else ""},
                    "note": "Chèn lại giá trị (công thức ghi lại dạng chuỗi RAW); ghi chú/định dạng khôi phục bằng "
                            "sheets_set_note / sheets_format_cells theo previous_notes / previous_formats."}}

    return WritePlan("sheets_delete_rows", meta, view["title"],
                     f"Xóa {count} dòng ({start_row}–{start_row + count - 1}) của sheet '{view['title']}'", apply,
                     changes, warnings, blocked, target)


def _format_args(background: str, bold: str, number_format: str) -> tuple[str | None, bool | None, str | None]:
    background = background.strip()
    if background and background.lower() != "none" and not _HEX.match(background):
        raise BackendError("invalid_argument", "background phải là #RRGGBB, 'none' (xóa màu) hoặc chuỗi rỗng (giữ nguyên)")
    if bold not in {"keep", "on", "off"}:
        raise BackendError("invalid_argument", "bold phải là keep, on hoặc off")
    number_format = number_format.strip()
    if len(number_format) > MAX_NUMBER_FORMAT_CHARS:
        raise BackendError("invalid_argument", f"number_format dài hơn {MAX_NUMBER_FORMAT_CHARS} ký tự")
    parsed = ("" if background.lower() == "none" else background.lower()) if background else None, \
        {"keep": None, "on": True, "off": False}[bold], \
        ("" if number_format.lower() == "none" else number_format) if number_format else None
    if parsed == (None, None, None):
        raise BackendError("invalid_argument", "cần đổi ít nhất một trong background, bold, number_format")
    return parsed


def plan_format_range(source: Any, spreadsheet_id: str, range_: str, background: str = "", bold: str = "keep",
                      number_format: str = "") -> WritePlan:
    new_background, new_bold, new_format = _format_args(background, bold, number_format)
    meta = spreadsheet_meta(source, spreadsheet_id)
    title, cells = split_range(range_)
    view = sheet_view(source, meta["file_id"], title)
    try:
        r0, r1, c0, c1 = parse_bounded(cells)
    except ValueError:
        raise BackendError("invalid_argument", "range định dạng phải có ô cụ thể, ví dụ Sheet1!B2:D5") from None
    if (r1 - r0) * (c1 - c0) > MAX_FORMAT_CELLS:
        raise BackendError("invalid_argument", f"range có {(r1 - r0) * (c1 - c0)} ô, tối đa {MAX_FORMAT_CELLS}")
    grid = source.grid(meta["file_id"], view["title"], cells)
    changes, previous = [], []
    for row in range(r0, r1):
        for col in range(c0, c1):
            cell = grid.cell(row, col)
            before = cell.format_view()
            after = {"background": before["background"] if new_background is None else (new_background or None),
                     "bold": before["bold"] if new_bold is None else new_bold,
                     "number_format": before["number_format"] if new_format is None else (new_format or None)}
            previous.append({"cell": a1(row, col), **before})
            if after != before:
                change = {"cell": a1(row, col), "kind": "format", "before": _format_text(before),
                          "after": _format_text(after)}
                if new_format is not None and not cell.empty:
                    change["value_after"] = _text(display_value(_number(cell), new_format or None))
                changes.append(change)
    target = f"{quoted(view['title'])}!{cells}"

    def apply() -> dict[str, Any]:
        result = source.format_range(meta["file_id"], view, (r0, r1, c0, c1), background=new_background,
                                     bold=new_bold, number_format=new_format)
        return {**_base(meta), "sheet": view["title"], "range": target, **result, "previous_formats": previous,
                "undo": "gọi sheets_format_cells theo từng ô của previous_formats để khôi phục"}

    return WritePlan("sheets_format_cells", meta, view["title"], f"Đổi định dạng {len(changes)} ô trong {target}",
                     apply, changes, [], None, target)


def _number(cell: Cell) -> Any:
    if isinstance(cell.raw, (int, float)) and not isinstance(cell.raw, bool):
        return cell.raw
    text = cell.text.replace(",", "")
    try:
        return float(text) if "." in text else int(text)
    except ValueError:
        return cell.value


def _format_text(fmt: dict[str, Any]) -> str:
    parts = [f"nền {fmt['background']}" if fmt["background"] else "nền mặc định", "đậm" if fmt["bold"] else "thường"]
    if fmt["number_format"]:
        parts.append(f"số {fmt['number_format']}")
    return ", ".join(parts)


def plan_set_note(source: Any, spreadsheet_id: str, cell: str, note: str) -> WritePlan:
    if len(note) > MAX_NOTE_CHARS:
        raise BackendError("invalid_argument", f"note dài hơn {MAX_NOTE_CHARS} ký tự")
    meta = spreadsheet_meta(source, spreadsheet_id)
    title, ref = split_range(cell)
    view = sheet_view(source, meta["file_id"], title)
    try:
        row, col = parse_cell(ref)
    except ValueError:
        raise BackendError("invalid_argument", "cell phải là một ô A1, ví dụ Sheet1!B3") from None
    grid = source.grid(meta["file_id"], view["title"], a1(row, col))
    previous = grid.cell(row, col).note or ""
    target = f"{quoted(view['title'])}!{a1(row, col)}"
    changes = [] if previous == note else [{"cell": a1(row, col), "kind": "note", "before": previous, "after": note}]

    def apply() -> dict[str, Any]:
        result = source.set_note(meta["file_id"], view, row, col, note)
        return {**_base(meta), "sheet": view["title"], "cell": target, **result, "previous_note": previous,
                "undo": {"tool": "sheets_set_note", "args": {"spreadsheet_id": meta["file_id"], "cell": target,
                                                             "note": previous}}}

    return WritePlan("sheets_set_note", meta, view["title"],
                     ("Xóa ghi chú" if not note else "Đặt ghi chú") + f" ô {target}", apply, changes, [], None, target)


# Đối số của từng tool trong `sheets_preview_write` (tên → (kiểu, bắt buộc)).
PREVIEW_ARGS: dict[str, dict[str, tuple[type, bool]]] = {
    "sheets_update_cells": {"spreadsheet_id": (str, True), "range": (str, True), "values": (str, True),
                             "allow_formula_overwrite": (bool, False)},
    "sheets_append_rows": {"spreadsheet_id": (str, True), "range": (str, True), "values": (str, True)},
    "sheets_insert_rows": {"spreadsheet_id": (str, True), "sheet": (str, True), "before_row": (int, True),
                           "count": (int, True), "values": (str, False), "column": (str, False)},
    "sheets_delete_rows": {"spreadsheet_id": (str, True), "sheet": (str, True), "start_row": (int, True),
                           "count": (int, True), "allow_formula_overwrite": (bool, False)},
    "sheets_format_cells": {"spreadsheet_id": (str, True), "range": (str, True), "background": (str, False),
                            "bold": (str, False), "number_format": (str, False)},
    "sheets_set_note": {"spreadsheet_id": (str, True), "cell": (str, True), "note": (str, True)},
}
PLANNERS: dict[str, Callable[..., WritePlan]] = {
    "sheets_update_cells": lambda source, a: plan_update_values(
        source, a["spreadsheet_id"], a["range"], a["values"], a.get("allow_formula_overwrite", False)),
    "sheets_append_rows": lambda source, a: plan_append_values(source, a["spreadsheet_id"], a["range"], a["values"]),
    "sheets_insert_rows": lambda source, a: plan_insert_rows(
        source, a["spreadsheet_id"], a["sheet"], a["before_row"], a["count"], a.get("values", ""), a.get("column", "A")),
    "sheets_delete_rows": lambda source, a: plan_delete_rows(
        source, a["spreadsheet_id"], a["sheet"], a["start_row"], a["count"], a.get("allow_formula_overwrite", False)),
    "sheets_format_cells": lambda source, a: plan_format_range(
        source, a["spreadsheet_id"], a["range"], a.get("background", ""), a.get("bold", "keep"),
        a.get("number_format", "")),
    "sheets_set_note": lambda source, a: plan_set_note(source, a["spreadsheet_id"], a["cell"], a["note"]),
}


def preview_args(tool: str, text: str) -> dict[str, Any]:
    """Đối số JSON (object) của tool ghi cần xem trước; sai kiểu/thiếu/thừa → `invalid_argument`."""
    spec = PREVIEW_ARGS.get(tool)
    if spec is None:
        raise BackendError("preview_not_supported", f"không có bản xem trước cho tool '{tool}'")
    # Mọi tool ghi nhận thêm `account` (tài khoản đã kết nối, Spec 131); planner bỏ qua.
    spec = {**spec, "account": (str, False)}
    try:
        args = json.loads(text)
    except ValueError:
        raise BackendError("invalid_argument", "args phải là chuỗi JSON object") from None
    if not isinstance(args, dict):
        raise BackendError("invalid_argument", "args phải là chuỗi JSON object")
    unknown = sorted(set(args) - set(spec))
    if unknown:
        raise BackendError("invalid_argument", f"đối số lạ của {tool}: {', '.join(unknown)}")
    for name, (kind, required) in spec.items():
        if name not in args:
            if required:
                raise BackendError("invalid_argument", f"thiếu đối số {name} của {tool}")
            continue
        value = args[name]
        if kind is int and (not isinstance(value, int) or isinstance(value, bool)):
            raise BackendError("invalid_argument", f"{name} phải là số nguyên")
        if kind is not int and not isinstance(value, kind):
            raise BackendError("invalid_argument", f"{name} phải là {kind.__name__}")
    return args
