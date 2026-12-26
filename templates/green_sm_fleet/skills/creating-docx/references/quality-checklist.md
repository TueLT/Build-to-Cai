# Word: API helper và checklist chất lượng

Phỏng theo skill `doc` của github.com/openai/skills (Apache-2.0), đã sửa đổi: bỏ bước render DOCX → PDF → PNG
(sandbox không có LibreOffice/Poppler/pdf2image), bỏ phần cài package và quy ước thư mục; thêm helper
`scripts/docx_helpers.py` và quy ước của Template.

## API `scripts/docx_helpers.py`

Nạp: `import sys; sys.path.insert(0, "/work/skills/creating-docx/scripts")` rồi `from docx_helpers import *`.

| Hàm | Việc |
|---|---|
| `new_document(title=None, font="Calibri", size_pt=11, paper="A4", margin_cm=2.0)` | Tài liệu mới, font thống nhất (kể cả heading), giấy dọc `paper` (A3/A4/A5/Letter/Legal) và lề `margin_cm`; `title` thành tiêu đề (style Title) |
| `add_heading(doc, text, level=1)` | Heading cấp 1–3 |
| `add_paragraph(doc, text, bold=False, italic=False, align=None)` | Đoạn văn; `align`: left/center/right/justify |
| `add_bullets(doc, items, numbered=False)` | Danh sách; mục là chuỗi hoặc `(chuỗi, cấp)` với cấp 0–2 |
| `add_table(doc, header, rows, numeric_cols=None, decimals=None, style="Table Grid", caption=None, locale="vi")` | Bảng; cột số tự nhận (mọi ô có giá trị là số) hoặc khai theo chỉ số 0; cột số căn phải; số và ngày theo `locale` (`vi`: `1.234,5`, `dd/mm/yyyy`; `en`: `1,234.5`, `mm/dd/yyyy`); header đậm, lặp khi sang trang |
| `add_sources_section(doc, data_as_of, sources, assumptions=(), unverified=(), status="Dự thảo", title="Nguồn và giả định")` | Phần nguồn và giả định; `status` là chữ bất kỳ không rỗng; từ chối "Đã xác nhận" khi còn phần chưa xác minh |
| `format_number(value, decimals=None, locale="vi")` | Số → chuỗi theo locale (`vi`: `1.234,5`) |
| `format_date(value, locale="vi")` | Ngày/giờ → chuỗi theo locale (`vi`: `dd/mm/yyyy`) |
| `file_name(kind, scope, start=None, end=None, ext="docx")` | `<Loai>_<pham-vi>_<tu-ngay>_<den-ngay>.docx`, bỏ dấu, ngày yyyy-mm-dd; không truyền ngày thì `<Loai>_<pham-vi>.docx` |
| `save(doc, name_or_path)` | Lưu vào `/work/<ten-file>.docx`; từ chối tên không ASCII/có khoảng trắng |
| `summarize(path, sources_title=...)` | Mở lại file: khổ giấy và lề, heading, số đoạn, kích thước bảng, có phần nguồn (truyền `sources_title` nếu đã đổi `title=`), placeholder sót |

`locale` là tên trong `LOCALES` (`"vi"` mặc định, `"en"`) hoặc dict ghi đè từng khóa (`thousands`, `decimal`, `date`,
`datetime`). Font mặc định trung tính; theo font/brand của requester hoặc file mẫu khi có.

Cần định dạng khác (hướng giấy ngang, ngắt trang, ảnh) thì dùng thẳng python-docx trên `doc`:
`doc.add_page_break()`, `doc.add_picture("/work/bieu-do.png", width=docx.shared.Cm(15))` (ảnh biểu đồ vẽ bằng
matplotlib, lưu PNG vào `/work` trước, `dpi=200`).

## Chất lượng

- Tài liệu sẵn sàng gửi: font, cỡ chữ, khoảng cách và lề nhất quán; phân cấp heading rõ; không dùng style mặc định lộn xộn.
- Không lỗi trình bày: bảng vỡ cột, chữ chồng nhau, ký tự không đọc được, bảng quá rộng (> 7 cột thì tách bảng hoặc
  bỏ cột phụ).
- Bảng và biểu đồ đọc được, căn đúng: cột số căn phải, đơn vị ở header ("Số lượng (đơn vị)").
- Chỉ dùng dấu gạch nối ASCII `-`; tránh U+2011 (non-breaking hyphen) và các loại gạch Unicode khác trong mã/tên file.
- Trích dẫn đọc được bằng người: tên nguồn, không để token của tool, ID nội bộ hay chuỗi placeholder.

## Kiểm tra cuối (thay cho render)

- Sandbox không render được trang: kiểm tra bằng `summarize(path)` — đúng thứ tự heading, đủ bảng, có "Nguồn và giả
  định", `leftover_placeholders` rỗng.
- Bảng phức tạp hoặc bố cục quan trọng: nói với requester nên xem lại trong Word (chưa xem được bản render).
- Không để lại file trung gian không cần trong `/work` (ảnh nháp, bản thử); chỉ `files_save` file cuối.
