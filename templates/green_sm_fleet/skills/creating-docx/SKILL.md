---
skill_id: creating-docx
name: Creating Word documents
description: >-
  Dùng khi requester cần kết quả dạng file Word (.docx) mới; dựng bằng python-docx và helper của skill trong sandbox_run
  rồi lưu bằng files_save.
required_tools: [sandbox_run, files_save]
---
# Tạo file Word (.docx)

Dựng file Word mới.

## Khi nào dùng
- Điền vào file mẫu requester đính kèm thì dùng skill `filling-document-templates` thay.

## Cách làm
1. Chạy bằng `sandbox_run` (Python; có python-docx, openpyxl, python-pptx, pandas, matplotlib):

```python
import sys; sys.path.insert(0, "/work/skills/creating-docx/scripts")
from docx_helpers import *
doc = new_document("Báo cáo tuần")                    # A4, lề 2 cm; theo requester khi có
add_paragraph(doc, "Kết luận: ...", bold=True)
add_heading(doc, "Mục A", level=1)
add_table(doc, ["Mã", "Số lượng (đơn vị)"], rows)     # ô số là số Python
add_bullets(doc, ["Việc cần làm 1", "Việc cần làm 2"])
add_sources_section(doc, data_as_of="<mốc dữ liệu>", sources=[...], assumptions=[...],
                    unverified=[...], status="Dự thảo")
path = save(doc, file_name("Bao-cao", "khu-vuc-1", start, end))   # ngày yyyy-mm-dd
print(summarize(path))
```

## Luật
- Không mạng, không `pip install`, không LibreOffice; chỉ ghi được `/work` và `/tmp`.
- Mở bằng đoạn tóm tắt kết luận; rồi heading cấp 1–2 theo phần, bảng cho số liệu, danh sách cho việc cần làm.
- Trường thiếu để trống và ghi lý do.
- Cuối có phần "Nguồn và giả định" (`add_sources_section`); trạng thái mặc định Dự thảo, còn phần chưa xác minh thì không là Đã xác nhận.
- Không ID nội bộ, handle nguồn hay placeholder; thời điểm dạng "HH:MM ngày DD/MM/YYYY" (theo data_as_of).
- Tên file ASCII `<Loai>_<pham-vi>_<tu-ngay>_<den-ngay>.docx` (`file_name(...)`; không có kỳ thì bỏ ngày).

## Kết quả
- Cùng đoạn code, `summarize(path)` mở lại file, in heading, số bảng, phần nguồn, placeholder sót; sửa rồi chạy lại trước khi trả lời.
- Lưu bằng `files_save` với `file_id` `rf_…` của file vừa tạo (từ kết quả `sandbox_run` hoặc `files_list`).
- Trả lời nêu tên file và trạng thái bản.

## Tham khảo
- Phỏng theo skill `doc` của github.com/openai/skills (Apache-2.0), đã sửa đổi. Giấy phép gốc: `LICENSE.txt`.
- `references/quality-checklist.md`: API, checklist chất lượng — `skill_load("creating-docx", "references/quality-checklist.md")`.
- `scripts/docx_helpers.py`: helper ở bước 1.
