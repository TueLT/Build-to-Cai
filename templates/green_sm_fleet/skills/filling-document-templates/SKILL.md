---
skill_id: filling-document-templates
name: Filling document templates
description: Dùng khi requester đính kèm file mẫu Word/Excel (.docx/.xlsx) và cần kết quả điền vào mẫu đó; điền bản sao bằng scripts/fill_template.py trong sandbox_run rồi lưu bằng files_save
required_tools: [sandbox_run, files_save]
---
# Điền file mẫu Word/Excel

## Khi nào dùng

Requester đính kèm mẫu `.docx`/`.xlsx` và cần kết quả theo đúng mẫu. Không có mẫu thì dùng `creating-docx` hoặc
`creating-xlsx`, không hỏi lại chỉ vì thiếu mẫu. Code chạy bằng `sandbox_run` (Python; có python-docx, openpyxl,
pandas). Không mạng, không `pip install`; chỉ ghi được `/work` và `/tmp`.

## Cách làm

1. `files_list` để thấy mẫu; mẫu là file hội thoại (`cf_…`) thì `files_read` để đặt vào `/work`.
2. Xem mẫu trước, rồi điền **bản sao** (không bao giờ ghi đè file mẫu):

```python
import sys; sys.path.insert(0, "/work/skills/filling-document-templates/scripts")
from fill_template import list_placeholders, fill_docx, fill_xlsx
print(list_placeholders("/work/<mau>.docx"))
report = fill_docx("/work/<mau>.docx", "/work/<Loai>_<pham-vi>_<tu-ngay>_<den-ngay>.docx", values)
print(report)   # replaced / missing / leftover
```

Excel: `fill_xlsx(src, dst, values, cells={"Kết quả!B3": 12})` — ô chỉ chứa `{{key}}` hoặc tên vùng nhận giá trị giữ
kiểu. Mẫu không có placeholder (bảng trống, ô cần điền): xem `skill_load("filling-document-templates",
"references/filling-guide.md")`.

## Luật

- Đọc đúng mục requester chỉ: tên sheet/bảng, thứ tự và tên cột, định dạng, dòng tổng, chữ ký; giữ style của mẫu.
- Số liệu chỉ từ tool, agent con hoặc code đã chạy trong yêu cầu; trường thiếu để trống và ghi lý do. Ô số là số,
  ngày đúng kiểu. Mẫu mơ hồ: ghi lựa chọn vào phần giả định.
- Thêm "Nguồn và giả định" (cuối Word hoặc sheet riêng) nếu mẫu không cấm: mốc dữ liệu, nguồn, giả định, phần chưa
  xác minh, trạng thái Dự thảo/Đã xác nhận.
- Không ID nội bộ, handle nguồn trong chữ. Tên file ASCII `<Loai>_<pham-vi>_<tu-ngay>_<den-ngay>.<ext>`.

## Kiểm tra và giao file

`missing`/`leftover` phải rỗng (hoặc giải thích được); mở lại file trong cùng code, in sheet/bảng, số dòng, phần lệch
mẫu. Lưu bằng `files_save` với `file_id` `rf_…` của bản đã điền (từ kết quả `sandbox_run` hoặc `files_list`); trả lời
nêu tên file, trạng thái và việc còn cần xác minh.
