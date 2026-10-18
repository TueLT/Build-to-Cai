---
skill_id: creating-xlsx
name: Creating Excel workbooks
description: >-
  Dùng khi requester cần kết quả dạng bảng tính Excel (.xlsx) mới; dựng bằng openpyxl trong sandbox_run rồi lưu bằng
  files_save.
required_tools: [sandbox_run, files_save]
---
# Tạo file Excel (.xlsx)

Dựng bảng tính mới.

## Khi nào dùng
- Điền vào file mẫu requester đính kèm thì dùng skill `filling-document-templates` thay.

## Cách làm
1. Chạy bằng `sandbox_run` (Python; có openpyxl, pandas, matplotlib, python-docx, python-pptx). Viết code openpyxl theo mẫu ở `references/openpyxl-examples.md`, ghi file ra `/work/<ten-file>.xlsx`.

## Luật
- Không mạng, không `pip install`; chỉ ghi được `/work` và `/tmp`.
- Trường thiếu để trống và ghi lý do.
- Sheet đầu là kết quả, dòng đầu tóm tắt kết luận; một sheet một bảng, tên sheet ngắn, không `[ ] : * ? / \`.
- Ô số là số, ngày là kiểu ngày (`dd/mm/yyyy`), tỉ lệ là số với định dạng %; đơn vị ghi ở header ("Số lượng (đơn vị)"). Định dạng số/ngày theo yêu cầu hoặc mẫu của requester khi có (mặc định `dd/mm/yyyy`).
- Dòng tổng dùng công thức (`=SUM(...)`), không ghi cứng số đã cộng.
- Header đậm, freeze dòng header, bật filter, độ rộng cột vừa nội dung.
- Sheet cuối "Nguồn và giả định": mốc dữ liệu, nguồn đã dùng, giả định, phần chưa xác minh, trạng thái bản (mặc định Dự thảo, hoặc nhãn theo quy ước của requester; còn dữ liệu chưa xác minh thì không được đánh "Đã xác nhận").
- Chữ cho người đọc: không ID nội bộ, handle nguồn hay placeholder; thời điểm dạng "HH:MM ngày DD/MM/YYYY" (theo data_as_of).
- Tên file ASCII, không dấu/khoảng trắng: `<Loai>_<pham-vi>_<tu-ngay>_<den-ngay>.xlsx` (ngày yyyy-mm-dd; không có kỳ thì `<Loai>_<pham-vi>.xlsx`).

## Kết quả
- Trong cùng đoạn code, mở lại file bằng `openpyxl.load_workbook` và in tên sheet, số dòng, header của từng sheet; sửa lỗi rồi chạy lại trước khi trả lời.
- Lưu bằng `files_save` với `file_id` `rf_…` của file vừa tạo (lấy từ kết quả `sandbox_run` hoặc `files_list`).
- Trả lời nêu tên file, các sheet, số dòng và trạng thái bản.

## Tham khảo
- Phỏng theo skill `spreadsheet` của github.com/openai/skills (Apache-2.0), đã sửa đổi. Giấy phép gốc: `LICENSE.txt`.
- `references/openpyxl-examples.md`: mẫu code — `skill_load("creating-xlsx", "references/openpyxl-examples.md")`.
- `references/formatting-rules.md`: luật định dạng và công thức chi tiết.
