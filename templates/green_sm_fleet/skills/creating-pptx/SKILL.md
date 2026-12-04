---
skill_id: creating-pptx
name: Creating PowerPoint decks
description: >-
  Dùng khi requester cần slide trình bày (.pptx); dựng bằng python-pptx và scripts/deck.py (16:9) trong sandbox_run rồi
  lưu bằng files_save.
required_tools: [sandbox_run, files_save]
---
# Tạo slide PowerPoint (.pptx)

Dựng deck trình bày 16:9.

## Cách làm
1. Chạy bằng `sandbox_run` (Python; có python-pptx, matplotlib, pandas, openpyxl, python-docx):

```python
import sys; sys.path.insert(0, "/work/skills/creating-pptx/scripts")
from deck import Deck, file_name, summarize
deck = Deck()                                   # 16:9, font/màu trung tính; theo brand requester khi có
deck.title_slide("Báo cáo tuần", "<mốc dữ liệu>")
deck.bullets_slide("Kết luận của slide", ["Ý chính", ("Dòng phụ", 1)])
deck.table_slide("Mục A cao nhất tuần này", header, rows)         # ô số là số Python
deck.chart_slide("Thông điệp của biểu đồ", "/work/bieu-do.png")   # PNG từ matplotlib
deck.sources_slide(data_as_of="...", sources=[...], unverified=[...], status="Dự thảo")
path = deck.save(file_name("Trinh-bay", "khu-vuc-1", start, end))   # ngày yyyy-mm-dd, bỏ nếu không có kỳ
print(deck.warnings, summarize(path))
```

## Luật
- Không mạng, không `pip install`, không Node/LibreOffice; chỉ ghi được `/work` và `/tmp`.
- Mở bằng slide tiêu đề; slide thứ hai tóm tắt kết luận.
- Mỗi slide một ý; tiêu đề nói kết luận, không chỉ nêu chủ đề. Tối đa 6 dòng ngắn; giải thích dài để trong `notes`.
- So sánh dùng biểu đồ (bar nhóm, line theo thời gian); bảng chi tiết ≤ 8 cột, ≤ 12 dòng.
- Slide cuối "Nguồn và giả định"; trạng thái mặc định Dự thảo, còn phần chưa xác minh thì không là Đã xác nhận.
- Không ID nội bộ, handle nguồn hay placeholder; thời điểm dạng "HH:MM ngày DD/MM/YYYY" (theo data_as_of).
- Tên file ASCII `<Loai>_<pham-vi>_<tu-ngay>_<den-ngay>.pptx` (`file_name(...)`; bỏ phần ngày nếu không có kỳ).

## Kết quả
- Cùng đoạn code, `summarize(path)` mở lại file: số slide, tiêu đề, số dòng, shape tràn khung. Có `deck.warnings` hoặc `out_of_bounds` thì rút gọn/tách slide rồi chạy lại trước khi trả lời.
- Lưu bằng `files_save` với `file_id` `rf_…` của file vừa tạo (từ kết quả `sandbox_run` hoặc `files_list`).
- Trả lời nêu tên file và số slide.

## Tham khảo
- `references/deck-api.md`: API, cách vẽ biểu đồ — `skill_load("creating-pptx", "references/deck-api.md")`.
- `scripts/deck.py`: helper ở bước 1.
