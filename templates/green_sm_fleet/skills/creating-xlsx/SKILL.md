---
skill_id: creating-xlsx
name: Creating Excel workbooks
description: Dùng khi requester cần kết quả dạng bảng tính Excel (.xlsx) mới; dựng bằng openpyxl trong sandbox_run rồi lưu bằng files_save
required_tools: [sandbox_run, files_save]
---
# Tạo file Excel (.xlsx)

Phỏng theo skill `spreadsheet` của github.com/openai/skills (Apache-2.0), đã sửa đổi.

## Khi nào dùng

Requester cần bảng tính mới. Điền vào file mẫu requester đính kèm thì dùng skill `filling-document-templates`.
Code chạy bằng `sandbox_run` (Python; có openpyxl, pandas, matplotlib, python-docx, python-pptx). Không mạng, không
`pip install`; chỉ ghi được `/work` và `/tmp`.

## Cách làm

1. Số liệu chỉ lấy từ tool, agent con hoặc code đã chạy trong yêu cầu; trường thiếu để trống và ghi lý do.
2. Viết code openpyxl theo mẫu trong `references/openpyxl-examples.md` (đọc bằng
   `skill_load("creating-xlsx", "references/openpyxl-examples.md")`); luật định dạng và công thức chi tiết ở
   `references/formatting-rules.md`. Ghi file ra `/work/<ten-file>.xlsx`.

## Luật trình bày

- Sheet đầu là kết quả, dòng đầu tóm tắt kết luận; một sheet một bảng, tên sheet ngắn, không `[ ] : * ? / \`.
- Ô số là số, ngày là kiểu ngày (`dd/mm/yyyy`), tỉ lệ là số với định dạng %; đơn vị ghi ở header ("Quãng đường (km)").
- Dòng tổng dùng công thức (`=SUM(...)`), không ghi cứng số đã cộng.
- Header đậm, freeze dòng header, bật filter, độ rộng cột vừa nội dung.
- Sheet cuối "Nguồn và giả định": mốc dữ liệu, nguồn đã dùng, giả định, phần chưa xác minh, trạng thái Dự thảo/Đã
  xác nhận (còn dữ liệu chưa xác minh thì là Dự thảo).
- Chữ cho người đọc: không ID nội bộ, handle nguồn hay placeholder; thời điểm dạng "HH:MM ngày DD/MM/YYYY" (theo data_as_of).
- Tên file ASCII, không dấu/khoảng trắng: `<Loai>_<pham-vi>_<tu-ngay>_<den-ngay>.xlsx` (ngày yyyy-mm-dd).

## Kiểm tra và giao file

Trong cùng đoạn code, mở lại file bằng `openpyxl.load_workbook` và in tên sheet, số dòng, header của từng sheet; sửa
lỗi rồi chạy lại trước khi trả lời. Lưu cho requester bằng `files_save` với `file_id` `rf_…` của file vừa tạo (lấy từ
kết quả `sandbox_run` hoặc `files_list`). Trả lời nêu tên file, các sheet, số dòng và trạng thái bản.
