# Mẫu code openpyxl

Phỏng theo các ví dụ `references/examples/openpyxl/` của skill `spreadsheet` trong github.com/openai/skills
(Apache-2.0), đã sửa đổi: gộp thành một luồng, bỏ argparse, ghi vào `/work`, thêm cột có kiểu, sheet "Nguồn và giả
định" và bước mở lại để kiểm tra. Dữ liệu dưới đây là ví dụ; thay bằng số liệu thật của yêu cầu.

## 1. Bảng kết quả có kiểu, dòng tổng bằng công thức

```python
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

OUT = "/work/Bao-cao_doi-xe_2026-09-01_2026-09-07.xlsx"   # tên ASCII theo quy ước
HEADER_FILL = PatternFill("solid", fgColor="DDEBF7")

wb = Workbook()
ws = wb.active
ws.title = "Kết quả"

# Dòng 1: kết luận trước; dòng 3: header; dữ liệu từ dòng 4.
ws["A1"] = "Tổng quãng đường tuần tăng 8% so với tuần trước; XE-002 cần kiểm tra pin."
ws["A1"].font = Font(bold=True)
header = ["Mã xe", "Ngày", "Quãng đường (km)", "Tỉ lệ sẵn sàng"]
rows = [
    ("XE-001", date(2026, 9, 1), 182.5, 0.96),
    ("XE-002", date(2026, 9, 1), 97.0, 0.81),
    ("XE-003", date(2026, 9, 1), 150.25, 0.92),
]
HEADER_ROW = 3
for col, title in enumerate(header, start=1):
    cell = ws.cell(row=HEADER_ROW, column=col, value=title)
    cell.font = Font(bold=True)
    cell.fill = HEADER_FILL
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

for r, (code, day, km, ready) in enumerate(rows, start=HEADER_ROW + 1):
    ws.cell(row=r, column=1, value=code)                                  # mã: chuỗi
    ws.cell(row=r, column=2, value=day).number_format = "dd/mm/yyyy"      # ngày: kiểu ngày
    ws.cell(row=r, column=3, value=km).number_format = "#,##0.0"          # số: kiểu số
    ws.cell(row=r, column=4, value=ready).number_format = "0.0%"          # tỉ lệ: số + định dạng %

last = HEADER_ROW + len(rows)
total_row = last + 1
ws.cell(row=total_row, column=1, value="Tổng").font = Font(bold=True)
total = ws.cell(row=total_row, column=3, value=f"=SUM(C{HEADER_ROW + 1}:C{last})")   # công thức, không ghi cứng
total.number_format = "#,##0.0"
total.font = Font(bold=True)

ws.freeze_panes = f"A{HEADER_ROW + 1}"
ws.auto_filter.ref = f"A{HEADER_ROW}:{get_column_letter(len(header))}{last}"
for col in range(1, len(header) + 1):
    letter = get_column_letter(col)
    longest = max(len(str(c.value)) for c in ws[letter][HEADER_ROW - 1:] if c.value is not None)
    ws.column_dimensions[letter].width = min(max(10, longest + 2), 50)
```

## 2. Sheet "Nguồn và giả định"

```python
notes = wb.create_sheet("Nguồn và giả định")
notes.append(["Mục", "Nội dung"])
for cell in notes[1]:
    cell.font = Font(bold=True)
    cell.fill = HEADER_FILL
notes.append(["Mốc dữ liệu", "06:10 ngày 08/09/2026"])
notes.append(["Nguồn đã dùng", "Báo cáo vận hành tuần (tool chỉ số đội xe)"])
notes.append(["Giả định", "Ngày thiếu dữ liệu không tính vào trung bình"])
notes.append(["Phần chưa xác minh", "Quãng đường XE-002 ngày 01/09"])
notes.append(["Trạng thái", "Dự thảo"])
notes.column_dimensions["A"].width = 22
notes.column_dimensions["B"].width = 70
for row in notes.iter_rows(min_row=2):
    row[1].alignment = Alignment(wrap_text=True, vertical="top")

wb.save(OUT)
```

## 3. Mở lại để kiểm tra (cùng đoạn code)

```python
import json

from openpyxl import load_workbook

check = load_workbook(OUT)            # data_only=False: thấy công thức, không thấy giá trị đã tính
summary = {}
for name in check.sheetnames:
    sheet = check[name]
    summary[name] = {"rows": sheet.max_row, "cols": sheet.max_column,
                     "header": [c.value for c in sheet[HEADER_ROW if name == "Kết quả" else 1]]}
res = check["Kết quả"]
assert isinstance(res.cell(row=HEADER_ROW + 1, column=3).value, float), "cột số phải là số"
assert res.cell(row=HEADER_ROW + 1, column=2).is_date, "cột ngày phải là ngày"
assert str(res.cell(row=total_row, column=3).value).startswith("=SUM("), "dòng tổng phải là công thức"
print(json.dumps(summary, ensure_ascii=False))
```

In ra tóm tắt (tên sheet, số dòng, header), không in cả bảng. Lỗi thì sửa và chạy lại trước khi trả lời.

## 4. Từ DataFrame pandas

```python
import pandas as pd

df = pd.DataFrame(rows, columns=header)          # số liệu đã tính bằng pandas
ws = wb.create_sheet("Chi tiết")
ws.append(list(df.columns))
for record in df.itertuples(index=False):
    ws.append([v.to_pydatetime() if hasattr(v, "to_pydatetime") else v for v in record])
for cell in ws["B"][1:]:
    cell.number_format = "dd/mm/yyyy"
```

`df.to_excel` cũng được, nhưng sau đó vẫn mở bằng openpyxl để đặt định dạng số/ngày, header, freeze và filter.

## 5. Biểu đồ Excel gốc (khi cần)

```python
from openpyxl.chart import BarChart, Reference

chart = BarChart()
chart.title = "Quãng đường theo xe (km)"
data = Reference(ws, min_col=3, min_row=HEADER_ROW, max_row=last)       # gồm header làm tên series
cats = Reference(ws, min_col=1, min_row=HEADER_ROW + 1, max_row=last)
chart.add_data(data, titles_from_data=True)
chart.set_categories(cats)
ws.add_chart(chart, "F3")
```

## 6. Đọc file Excel có sẵn

```python
from openpyxl import load_workbook

wb = load_workbook("/work/<ten-file>.xlsx", data_only=False)
for name in wb.sheetnames:
    sheet = wb[name]
    print(name, sheet.max_row, sheet.max_column)
    for row in sheet.iter_rows(min_row=1, max_row=min(sheet.max_row, 5), values_only=True):
        print(row)
```

Bảng lớn thì đọc bằng `pandas.read_excel(path, sheet_name=None)` và chỉ in số dòng/cột, vài dòng đầu.
