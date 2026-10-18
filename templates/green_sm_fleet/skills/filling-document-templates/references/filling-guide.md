# Điền mẫu: API và các trường hợp

## API `scripts/fill_template.py`

Nạp: `import sys; sys.path.insert(0, "/work/skills/filling-document-templates/scripts")`.

| Hàm | Việc |
|---|---|
| `list_placeholders(path)` | Xem mẫu: placeholder `{{key}}`; `.docx` thêm heading và kích thước bảng; `.xlsx` thêm tên vùng (named range), sheet, số dòng/cột, dòng 1 |
| `fill_docx(src, dst, values, locale="vi")` | Thay `{{key}}` trong đoạn văn, bảng (kể cả bảng lồng, ô gộp), header/footer. Chữ thay thế mang style của run chứa ký tự đầu của placeholder; `\n` trong giá trị thành xuống dòng |
| `fill_xlsx(src, dst, values, cells=None, locale="vi")` | Ghi vào tên vùng trùng key, ô chỉ chứa `{{key}}` (giữ kiểu số/ngày), ô có `{{key}}` lẫn chữ (thay trong chuỗi), và ô chỉ định `cells={"Sheet!B3": v}`; style ô giữ nguyên, ngày ở ô General nhận định dạng ngày của `locale` (`vi`: `dd/mm/yyyy`) |

Cả hai `fill_*` từ chối `dst` trùng `src` và trả `{"output", "replaced", "missing", "leftover"}`
(`fill_xlsx` thêm `sheets_with_drawings`). Giá trị ngày/giờ Python thành chữ theo `locale` (Word; `vi`: `dd/mm/yyyy`) hoặc ô kiểu ngày (Excel). `locale` là tên
trong `LOCALES` (`"vi"` mặc định, `"en"`) hoặc dict ghi đè `date`, `datetime`, `xl_date`, `xl_datetime`. Số và chuỗi giữ
nguyên như truyền vào: tự định dạng số trước khi đưa vào `values` nếu mẫu cần.

## Mẫu không có placeholder

Mẫu thường là bảng trống hoặc biểu mẫu có ô để điền. Copy mẫu trước rồi sửa bản sao:

```python
import shutil
from openpyxl import load_workbook
dst = "/work/Bao-cao_khu-vuc-1.xlsx"
shutil.copyfile("/work/<mau>.xlsx", dst)          # mẫu giữ nguyên
wb = load_workbook(dst)
ws = wb["<sheet trong mẫu>"]
header_row = 3                                     # tìm dòng header bằng cách in vài dòng đầu
for offset, row in enumerate(rows):
    for col, value in enumerate(row, start=1):
        ws.cell(row=header_row + 1 + offset, column=col, value=value)   # style ô của mẫu giữ nguyên
wb.save(dst)
```

- Nhiều dòng hơn số dòng kẻ sẵn: chèn dòng (`ws.insert_rows`) phía trên dòng tổng rồi sửa dải `SUM` của dòng tổng;
  copy style dòng mẫu (`copy(cell._style)`) cho dòng mới.
- Word có bảng trống: `doc.tables[i]`, điền `cell.text` cho các ô; thiếu dòng thì `table.add_row()`; ô số căn phải.
- Giữ nguyên chữ ký, ngày ký, logo, footer của mẫu; không xóa phần requester không nhắc tới.

## Giới hạn cần báo requester

- openpyxl ghi lại biểu đồ/ảnh của mẫu (có thể mất định dạng) và bỏ shape, text box, form control, macro
  (`.xlsm` không hỗ trợ). Sheet trong `sheets_with_drawings` cần requester mở kiểm tra.
- python-docx không thay placeholder nằm trong text box, hyperlink, field hay chú thích; các chỗ đó hiện trong
  `leftover` — báo requester hoặc sửa tay bằng python-docx nếu xác định được vị trí.
- File `.doc`/`.xls` cũ không đọc được: nhờ requester lưu lại dạng `.docx`/`.xlsx`.
- Sandbox không render được trang: bố cục hiển thị (ngắt trang, độ rộng cột) nên được requester xem lại.

## Kiểm tra (cùng đoạn code với bước điền)

```python
import json
print(json.dumps(report, ensure_ascii=False))       # missing/leftover rỗng?
print(list_placeholders(report["output"]))          # còn placeholder nào không, sheet/bảng đúng mẫu không
```

In tóm tắt (tên sheet/bảng, số dòng, header, phần lệch mẫu), không in cả bảng. Sửa lỗi rồi chạy lại trước khi trả lời.
