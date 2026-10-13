---
skill_id: creating-docx
name: Creating Word documents
description: Dùng khi requester cần kết quả dạng file Word (.docx) mới; dựng bằng python-docx và helper của skill trong sandbox_run rồi lưu bằng files_save
required_tools: [sandbox_run, files_save]
---
# Tạo file Word (.docx)

Phỏng theo skill `doc` của github.com/openai/skills (Apache-2.0), đã sửa đổi.

## Khi nào dùng

Requester cần báo cáo/văn bản Word mới. Điền vào file mẫu requester đính kèm thì dùng skill
`filling-document-templates`. Code chạy bằng `sandbox_run` (Python; có python-docx, openpyxl, python-pptx, pandas,
matplotlib). Không mạng, không `pip install`, không LibreOffice; chỉ ghi được `/work` và `/tmp`.

## Cách làm

```python
import sys; sys.path.insert(0, "/work/skills/creating-docx/scripts")
from docx_helpers import *
doc = new_document("Báo cáo tuần đội xe")
add_paragraph(doc, "Kết luận: ...", bold=True)
add_heading(doc, "Số liệu chính", level=1)
add_table(doc, ["Mã xe", "Quãng đường (km)"], rows)   # ô số là số Python
add_bullets(doc, ["Việc cần làm 1", "Việc cần làm 2"])
add_sources_section(doc, data_as_of="06:10 ngày 08/09/2026", sources=[...], assumptions=[...],
                    unverified=[...], status="Dự thảo")
path = save(doc, file_name("Bao-cao", "doi-xe", "2026-09-01", "2026-09-07"))
print(summarize(path))
```

Chi tiết API và checklist chất lượng: `skill_load("creating-docx", "references/quality-checklist.md")`.

## Luật trình bày

- Mở bằng đoạn tóm tắt kết luận; rồi heading cấp 1–2 theo phần, bảng cho số liệu, danh sách cho việc cần làm.
- Số liệu chỉ từ tool, agent con hoặc code đã chạy trong yêu cầu; trường thiếu để trống và ghi lý do.
- Cuối có phần "Nguồn và giả định" (`add_sources_section`); còn phần chưa xác minh thì trạng thái là Dự thảo.
- Không ID nội bộ, handle nguồn hay placeholder trong chữ; thời điểm dạng "HH:MM ngày DD/MM/YYYY" (theo data_as_of).
- Tên file ASCII `<Loai>_<pham-vi>_<tu-ngay>_<den-ngay>.docx` (`file_name(...)` dựng sẵn).

## Kiểm tra và giao file

Cùng đoạn code, `summarize(path)` mở lại file và in heading, số bảng, phần nguồn, placeholder sót; sửa rồi chạy lại
trước khi trả lời. Lưu cho requester bằng `files_save` với `file_id` `rf_…` của file vừa tạo (từ kết quả
`sandbox_run` hoặc `files_list`). Trả lời nêu tên file và trạng thái bản.
