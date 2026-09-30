"""Bố cục Sheet "làm cho người đọc" (Spec 032 §3): lưới có định dạng, phát hiện khối bảng, bảng HTML giữ bố cục.

Hai backend (`google_backend.GoogleApiBackend`, `FakeBackend`) trả cùng `SheetGrid`; module này không gọi mạng.

- `SheetGrid`: một vùng của một sheet — ô (`Cell`: giá trị hiển thị, công thức, ghi chú, đậm/nghiêng, màu nền/chữ, định
  dạng số), vùng gộp, hàng/cột ẩn, tọa độ tuyệt đối (0-based) để đổi sang A1.
- `outline(grid)`: vùng đã dùng, **khối bảng** (heuristic dưới), vùng gộp, hàng/cột ẩn, có màu/ghi chú/công thức.
- `render_html(grid, header_rows)`: `<table>` với `rowspan/colspan` cho ô gộp, style đậm/nghiêng/màu, `data-formula`,
  `data-note` (+ `title`), hàng/cột ẩn đánh dấu `data-hidden`, giá trị hiển thị giữ định dạng số.

Heuristic khối bảng (tất định, không đoán nội dung):

1. Tách vùng đã dùng thành dải hàng bởi hàng trống hoàn toàn, rồi mỗi dải thành khối bởi cột trống hoàn toàn (trong dải).
2. Dòng tiêu đề: dòng đầu khối chỉ có một ô có giá trị, ô đó gộp ngang ≥ 2 cột (hoặc dòng sau có ≥ 2 ô) → `title`.
3. Header: các dòng liền sau tiêu đề mà mọi ô có giá trị là chữ (không số, không công thức) và (có định dạng nổi — đậm
   hoặc nền màu — hoặc bị ô gộp dọc của dòng header trên phủ); dòng chữ đầu tiên không định dạng vẫn là header khi dòng
   sau có số/công thức. Tối đa `MAX_HEADER_ROWS`. Vùng gộp dọc bắt đầu trong header kéo header tới hết vùng gộp.
4. Tên cột = nối giá trị header theo cột (ô gộp phủ nhiều cột lặp lại cho từng cột), bỏ trùng liên tiếp, nối bằng " / ".
5. Dòng tổng: dòng dữ liệu có công thức `SUM/SUBTOTAL/AVERAGE…` hoặc ô đầu là "Tổng"/"Total" → `summary_rows`.
"""

import html
import re
from dataclasses import dataclass, field
from typing import Any

MAX_HEADER_ROWS = 4
MAX_LISTED = 50  # số vùng gộp / hàng ẩn liệt kê tối đa trong outline
_SUMMARY_FORMULA = re.compile(r"^=\s*(SUM|SUBTOTAL|AVERAGE|AVERAGEIF|SUMIF|SUMIFS|COUNT|COUNTA|COUNTIF|MIN|MAX)\s*\(",
                              re.IGNORECASE)
_SUMMARY_LABEL = re.compile(r"^\s*(tổng|tong|total|cộng|cong)\b", re.IGNORECASE)
_NUMERIC = re.compile(r"^[\s(+\-]*[\d.,\s]+%?\)?\s*[₫$€đ]?\s*$")


def column_letters(index: int) -> str:
    letters = ""
    index = max(index, 0) + 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters


def column_index(letters: str) -> int:
    index = 0
    for char in letters.upper():
        index = index * 26 + (ord(char) - ord("A") + 1)
    return index - 1


def a1(row: int, col: int) -> str:
    """(hàng, cột) 0-based → `B3`."""
    return f"{column_letters(col)}{row + 1}"


def a1_range(r0: int, r1: int, c0: int, c1: int) -> str:
    """Vùng 0-based, `r1`/`c1` loại trừ → `A1:C3` (một ô → `A1`)."""
    start, end = a1(r0, c0), a1(r1 - 1, c1 - 1)
    return start if start == end else f"{start}:{end}"


_CELL_REF = re.compile(r"^([A-Za-z]{1,3})([1-9][0-9]{0,6})$")


def parse_cell(ref: str) -> tuple[int, int]:
    """`B3` → (2, 1); sai dạng → ValueError."""
    match = _CELL_REF.match(ref.strip())
    if match is None:
        raise ValueError(f"ô '{ref}' không đúng dạng A1")
    return int(match.group(2)) - 1, column_index(match.group(1))


def parse_bounded(cells: str) -> tuple[int, int, int, int]:
    """`B2:D5` / `B2` → (r0, r1, c0, c1) 0-based, cuối loại trừ; vùng ngược → ValueError."""
    start, _, end = cells.strip().partition(":")
    r0, c0 = parse_cell(start)
    r1, c1 = parse_cell(end) if end else (r0, c0)
    if r1 < r0 or c1 < c0:
        raise ValueError("vùng A1 ngược (ô cuối đứng trước ô đầu)")
    return r0, r1 + 1, c0, c1 + 1


@dataclass
class Cell:
    value: Any = ""  # giá trị hiển thị (đã định dạng) — chuỗi, hoặc số khi nguồn không có bản định dạng
    formula: str | None = None
    note: str | None = None
    bold: bool = False
    italic: bool = False
    background: str | None = None  # "#rrggbb"; None = mặc định (trắng)
    color: str | None = None  # màu chữ; None = mặc định (đen)
    number_format: str | None = None
    raw: Any = None  # giá trị người nhập (số giữ kiểu số) nếu nguồn có; dùng cho dữ liệu hoàn tác

    @property
    def empty(self) -> bool:
        return (self.value is None or self.value == "") and not self.formula

    @property
    def text(self) -> str:
        if self.value is None:
            return ""
        if isinstance(self.value, bool):
            return "TRUE" if self.value else "FALSE"
        if isinstance(self.value, float) and self.value.is_integer():
            return str(int(self.value))
        return str(self.value)

    @property
    def numeric(self) -> bool:
        if isinstance(self.value, (int, float)) and not isinstance(self.value, bool):
            return True
        return bool(self.text) and _NUMERIC.match(self.text) is not None and any(ch.isdigit() for ch in self.text)

    @property
    def styled(self) -> bool:
        return self.bold or self.background is not None

    def format_view(self) -> dict[str, Any]:
        return {"background": self.background, "bold": self.bold, "number_format": self.number_format}


@dataclass
class SheetGrid:
    """Một vùng của sheet. `cells[i][j]` là ô (start_row + i, start_col + j); vùng gộp/ẩn theo tọa độ tuyệt đối."""

    title: str
    sheet_id: int
    row_count: int  # kích thước lưới của sheet (gridProperties)
    column_count: int
    start_row: int = 0
    start_col: int = 0
    cells: list[list[Cell]] = field(default_factory=list)
    merges: list[tuple[int, int, int, int]] = field(default_factory=list)  # (r0, r1, c0, c1), cuối loại trừ
    hidden_rows: set[int] = field(default_factory=set)
    hidden_cols: set[int] = field(default_factory=set)

    @property
    def height(self) -> int:
        return len(self.cells)

    @property
    def width(self) -> int:
        return max((len(row) for row in self.cells), default=0)

    def cell(self, row: int, col: int) -> Cell:
        """Ô theo tọa độ tuyệt đối; ngoài vùng → ô trống."""
        i, j = row - self.start_row, col - self.start_col
        if 0 <= i < len(self.cells) and 0 <= j < len(self.cells[i]):
            return self.cells[i][j]
        return Cell()

    def merge_at(self, row: int, col: int) -> tuple[int, int, int, int] | None:
        return next((m for m in self.merges if m[0] <= row < m[1] and m[2] <= col < m[3]), None)


def _used_bounds(grid: SheetGrid) -> tuple[int, int, int, int] | None:
    rows = [i for i, row in enumerate(grid.cells) if any(not cell.empty for cell in row)]
    if not rows:
        return None
    cols = [j for row in grid.cells for j, cell in enumerate(row) if not cell.empty]
    return (grid.start_row + rows[0], grid.start_row + rows[-1] + 1,
            grid.start_col + min(cols), grid.start_col + max(cols) + 1)


def _row_has_value(grid: SheetGrid, row: int, c0: int, c1: int) -> bool:
    # Ô bị vùng gộp phủ tính là có giá trị nếu ô gốc có giá trị (khối không bị cắt giữa vùng gộp).
    for col in range(c0, c1):
        merge = grid.merge_at(row, col)
        origin = grid.cell(merge[0], merge[2]) if merge else grid.cell(row, col)
        if not origin.empty:
            return True
    return False


def _col_has_value(grid: SheetGrid, col: int, r0: int, r1: int) -> bool:
    for row in range(r0, r1):
        merge = grid.merge_at(row, col)
        origin = grid.cell(merge[0], merge[2]) if merge else grid.cell(row, col)
        if not origin.empty:
            return True
    return False


def _runs(indices: list[int]) -> list[tuple[int, int]]:
    """Dãy chỉ số tăng dần → các đoạn liên tiếp (đầu, cuối loại trừ)."""
    runs: list[tuple[int, int]] = []
    for index in indices:
        if runs and runs[-1][1] == index:
            runs[-1] = (runs[-1][0], index + 1)
        else:
            runs.append((index, index + 1))
    return runs


def _row_values(grid: SheetGrid, row: int, c0: int, c1: int) -> list[Cell]:
    """Ô có giá trị trong dòng (ô bị gộp phủ không tính lại)."""
    found = []
    for col in range(c0, c1):
        merge = grid.merge_at(row, col)
        if merge is not None and (merge[0], merge[2]) != (row, col):
            continue
        cell = grid.cell(row, col)
        if not cell.empty:
            found.append(cell)
    return found


def _textual(cells: list[Cell]) -> bool:
    return bool(cells) and all(not cell.formula and not cell.numeric for cell in cells)


def _covered_from_above(grid: SheetGrid, row: int, c0: int, c1: int, top: int) -> bool:
    """Dòng có ô thuộc vùng gộp dọc bắt đầu từ dòng header phía trên (≥ `top`)."""
    return any(merge is not None and top <= merge[0] < row < merge[1]
               for merge in (grid.merge_at(row, col) for col in range(c0, c1)))


def _block(grid: SheetGrid, r0: int, r1: int, c0: int, c1: int) -> dict[str, Any]:
    title = None
    first = _row_values(grid, r0, c0, c1)
    top = r0
    if len(first) == 1 and r1 - r0 > 1:
        merge = grid.merge_at(r0, c0) or next(
            (grid.merge_at(r0, col) for col in range(c0, c1) if grid.merge_at(r0, col)), None)
        if (merge is not None and merge[3] - merge[2] >= 2) or len(_row_values(grid, r0 + 1, c0, c1)) >= 2:
            title = first[0].text
            top = r0 + 1
    header = 0
    for row in range(top, min(r1, top + MAX_HEADER_ROWS)):
        values = _row_values(grid, row, c0, c1)
        if not values and not _covered_from_above(grid, row, c0, c1, top):
            break
        if values and not _textual(values):
            break
        styled = any(cell.styled for cell in values)
        if header == 0 and not styled:
            nxt = _row_values(grid, row + 1, c0, c1) if row + 1 < r1 else []
            if nxt and not _textual(nxt):
                header = 1
            break
        if header > 0 and not styled and not _covered_from_above(grid, row, c0, c1, top):
            break
        header += 1
    # Vùng gộp dọc bắt đầu trong header kéo header tới hết vùng gộp.
    if header:
        end = top + header
        for merge in grid.merges:
            if top <= merge[0] < end and merge[2] < c1 and merge[3] > c0:
                end = max(end, min(merge[1], r1))
        header = min(end - top, MAX_HEADER_ROWS)
    columns = []
    for col in range(c0, c1):
        parts: list[str] = []
        for row in range(top, top + header):
            merge = grid.merge_at(row, col)
            text = (grid.cell(merge[0], merge[2]) if merge else grid.cell(row, col)).text.strip()
            if text and (not parts or parts[-1] != text):
                parts.append(text)
        columns.append({"column": column_letters(col), "label": " / ".join(parts),
                        **({"hidden": True} if col in grid.hidden_cols else {})})
    data_top = top + header
    summary = [row + 1 for row in range(data_top, r1)
               if any(_SUMMARY_FORMULA.match(cell.formula or "") for cell in _row_values(grid, row, c0, c1))
               or _SUMMARY_LABEL.match(grid.cell(row, c0).text or "")]
    block: dict[str, Any] = {"range": a1_range(r0, r1, c0, c1)}
    if title is not None:
        block["title"] = title
    block |= {"header_rows": header,
              "header_range": a1_range(top, top + header, c0, c1) if header else None,
              "data_range": a1_range(data_top, r1, c0, c1) if data_top < r1 else None,
              "data_rows": max(r1 - data_top, 0), "columns": columns,
              "hidden_rows": [row + 1 for row in range(r0, r1) if row in grid.hidden_rows],
              "summary_rows": summary}
    return block


def detect_blocks(grid: SheetGrid) -> list[dict[str, Any]]:
    bounds = _used_bounds(grid)
    if bounds is None:
        return []
    r0, r1, c0, c1 = bounds
    blocks = []
    for band0, band1 in _runs([row for row in range(r0, r1) if _row_has_value(grid, row, c0, c1)]):
        for col0, col1 in _runs([col for col in range(c0, c1) if _col_has_value(grid, col, band0, band1)]):
            blocks.append(_block(grid, band0, band1, col0, col1))
    return blocks


def header_rows_at(grid: SheetGrid) -> set[int]:
    """Dòng (tuyệt đối) là tiêu đề/header của một khối — hiển thị bằng `<th>`."""
    rows: set[int] = set()
    for block in detect_blocks(grid):
        start = parse_bounded(block["range"])[0]
        count = (1 if "title" in block else 0) + block["header_rows"]
        rows.update(range(start, start + count))
    return rows


def outline(grid: SheetGrid, *, scanned_truncated: bool = False) -> dict[str, Any]:
    bounds = _used_bounds(grid)
    cells = [cell for row in grid.cells for cell in row]
    merges = sorted(grid.merges)
    hidden_rows = sorted(grid.hidden_rows)
    hidden_cols = sorted(grid.hidden_cols)
    return {
        "title": grid.title, "sheet_id": grid.sheet_id,
        "grid_size": {"rows": grid.row_count, "columns": grid.column_count},
        "used_range": a1_range(*bounds) if bounds else None,
        "blocks": detect_blocks(grid),
        "merges": [a1_range(*merge) for merge in merges[:MAX_LISTED]],
        "hidden_rows": [row + 1 for row in hidden_rows[:MAX_LISTED]],
        "hidden_columns": [column_letters(col) for col in hidden_cols[:MAX_LISTED]],
        "has_colors": any(cell.background or cell.color for cell in cells),
        "formula_cells": sum(1 for cell in cells if cell.formula),
        "note_cells": sum(1 for cell in cells if cell.note),
        "bold_cells": sum(1 for cell in cells if cell.bold),
        "truncated": scanned_truncated or len(merges) > MAX_LISTED or len(hidden_rows) > MAX_LISTED,
    }


LEGEND = ("Bảng HTML giữ bố cục: rowspan/colspan = ô gộp; <th> = dòng tiêu đề/header của khối bảng; style = đậm/"
          "nghiêng/màu nền/màu chữ; data-formula = công thức (nội dung ô là giá trị hiển thị); data-note/title = ghi chú; "
          "data-hidden=\"row\"/\"column\" = hàng/cột bị ẩn trên Sheet; data-a1 = địa chỉ ô; giá trị giữ định dạng số "
          "hiển thị.")


def _style(cell: Cell) -> str:
    parts = []
    if cell.bold:
        parts.append("font-weight:bold")
    if cell.italic:
        parts.append("font-style:italic")
    if cell.background:
        parts.append(f"background:{cell.background}")
    if cell.color:
        parts.append(f"color:{cell.color}")
    return ";".join(parts)


def render_html(grid: SheetGrid, *, max_cells: int, header_rows: set[int] | None = None) -> tuple[str, int, bool]:
    """(html, số ô đã xuất, có cắt không). Ô gộp cắt theo vùng đọc; ô bị gộp phủ không xuất."""
    header_rows = header_rows if header_rows is not None else header_rows_at(grid)
    r_end, c_end = grid.start_row + grid.height, grid.start_col + grid.width
    lines = [f'<table data-sheet="{html.escape(grid.title, quote=True)}" '
             f'data-range="{a1_range(grid.start_row, max(r_end, grid.start_row + 1), grid.start_col, max(c_end, grid.start_col + 1))}">']
    emitted = 0
    truncated = False
    for row in range(grid.start_row, r_end):
        attrs = f' data-row="{row + 1}"' + (' data-hidden="row"' if row in grid.hidden_rows else "")
        cells_html = []
        for col in range(grid.start_col, c_end):
            merge = grid.merge_at(row, col)
            if merge is not None and (max(merge[0], grid.start_row), max(merge[2], grid.start_col)) != (row, col):
                continue  # ô bị ô gộp phủ
            if emitted >= max_cells:
                truncated = True
                break
            origin = grid.cell(merge[0], merge[2]) if merge else grid.cell(row, col)
            tag = "th" if row in header_rows else "td"
            parts = [f'data-a1="{a1(row, col)}"']
            if merge is not None:
                rowspan = min(merge[1], r_end) - row
                colspan = min(merge[3], c_end) - col
                if rowspan > 1:
                    parts.append(f'rowspan="{rowspan}"')
                if colspan > 1:
                    parts.append(f'colspan="{colspan}"')
            style = _style(origin)
            if style:
                parts.append(f'style="{style}"')
            if origin.formula:
                parts.append(f'data-formula="{html.escape(origin.formula, quote=True)}"')
            if origin.note:
                note = html.escape(origin.note, quote=True)
                parts.append(f'data-note="{note}" title="{note}"')
            if origin.number_format:
                parts.append(f'data-format="{html.escape(origin.number_format, quote=True)}"')
            if col in grid.hidden_cols:
                parts.append('data-hidden="column"')
            cells_html.append(f"<{tag} {' '.join(parts)}>{html.escape(origin.text)}</{tag}>")
            emitted += 1
        lines.append(f"<tr{attrs}>{''.join(cells_html)}</tr>")
        if truncated:
            break
    lines.append("</table>")
    return "\n".join(lines), emitted, truncated


def display_value(value: Any, number_format: str | None) -> Any:
    """Giá trị hiển thị gần đúng cho fake backend (Google trả sẵn `formattedValue`)."""
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not number_format:
        return value
    decimals = len(number_format.split(".", 1)[1].rstrip("%")) if "." in number_format else 0
    if number_format.endswith("%"):
        return f"{value * 100:,.{decimals}f}%"
    if "," in number_format:
        return f"{value:,.{decimals}f}"
    return f"{value:.{decimals}f}"
