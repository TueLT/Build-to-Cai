---
skill_id: creating-pptx
name: Creating PowerPoint decks
description: Dùng khi requester cần slide trình bày (.pptx); dựng bằng python-pptx và scripts/deck.py (16:9) trong sandbox_run rồi lưu bằng files_save
required_tools: [sandbox_run, files_save]
---
# Tạo slide PowerPoint (.pptx)

## Khi nào dùng

Requester cần deck trình bày. Code chạy bằng `sandbox_run` (Python; có python-pptx, matplotlib, pandas, openpyxl,
python-docx). Không mạng, không `pip install`, không Node/LibreOffice; chỉ ghi được `/work` và `/tmp`.

## Cách làm

```python
import sys; sys.path.insert(0, "/work/skills/creating-pptx/scripts")
from deck import Deck, file_name, summarize
deck = Deck()                                   # 16:9, font thống nhất
deck.title_slide("Tình hình đội xe tuần 36", "Dữ liệu đến 06:10 ngày 08/09/2026")
deck.bullets_slide("Tỉ lệ xe sẵn sàng giảm 4 điểm do chờ phụ tùng", ["Ý chính", ("Dòng phụ", 1)])
deck.table_slide("XE-002 chạy ít nhất tuần", header, rows)       # ô số là số Python
deck.chart_slide("Quãng đường tăng đều", "/work/quang-duong.png")  # PNG từ matplotlib
deck.sources_slide(data_as_of="...", sources=[...], unverified=[...], status="Dự thảo")
path = deck.save(file_name("Trinh-bay", "doi-xe", "2026-09-01", "2026-09-07"))
print(deck.warnings, summarize(path))
```

API, cách vẽ biểu đồ: `skill_load("creating-pptx", "references/deck-api.md")`.

## Luật trình bày

- Mở bằng slide tiêu đề; slide thứ hai tóm tắt kết luận.
- Mỗi slide một ý; tiêu đề nói kết luận, không chỉ nêu chủ đề. Tối đa 6 dòng ngắn; giải thích dài để trong `notes`.
- So sánh dùng biểu đồ (bar nhóm, line theo thời gian); bảng chi tiết ≤ 8 cột, ≤ 12 dòng.
- Số liệu chỉ từ tool, agent con hoặc code đã chạy trong yêu cầu.
- Slide cuối "Nguồn và giả định"; còn phần chưa xác minh thì là Dự thảo.
- Không ID nội bộ, handle nguồn hay placeholder; thời điểm dạng "HH:MM ngày DD/MM/YYYY" (theo data_as_of).
- Tên file ASCII `<Loai>_<pham-vi>_<tu-ngay>_<den-ngay>.pptx` (`file_name(...)`).

## Kiểm tra và giao file

Cùng đoạn code, `summarize(path)` mở lại file: số slide, tiêu đề, số dòng, shape tràn khung. Có `deck.warnings` hoặc
`out_of_bounds` thì rút gọn/tách slide rồi chạy lại trước khi trả lời. Lưu cho requester bằng `files_save` với
`file_id` `rf_…` của file vừa tạo (từ kết quả `sandbox_run` hoặc `files_list`). Trả lời nêu tên file và số slide.
