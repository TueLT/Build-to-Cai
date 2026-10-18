# Luật định dạng và công thức cho file Excel

Phỏng theo skill `spreadsheet` của github.com/openai/skills (Apache-2.0), đã sửa đổi: bỏ phần cài package, render bằng
LibreOffice/Poppler và quy ước thư mục của bản gốc; thêm quy ước của Template (ngôn ngữ của Template, "Nguồn và giả định", tên file).

## Công cụ

- `openpyxl` để tạo/sửa `.xlsx` và giữ định dạng; `pandas` để lọc/tính rồi ghi kết quả qua openpyxl.
- `openpyxl.chart` cho biểu đồ Excel gốc khi thật sự cần (bar/line đơn giản).
- `openpyxl` không tính công thức: file mở trong Excel sẽ tự tính. Khi kiểm tra trong sandbox, đọc lại công thức
  (`load_workbook(..., data_only=False)`) chứ không đọc giá trị đã tính (sẽ là `None`). Số cần nêu trong câu trả lời thì
  tính bằng Python từ cùng dữ liệu, không đọc từ ô công thức.
- Sandbox không có LibreOffice: không render được để xem. Kiểm tra bằng cách mở lại file và in cấu trúc; nói với
  requester rằng bố cục hiển thị nên xem lại trong Excel nếu bảng phức tạp.

## Công thức

- Giá trị suy ra dùng công thức thay vì ghi cứng kết quả; dòng tổng là `SUM` của dải ngay phía trên.
- Không dùng hàm mảng động (`FILTER`, `XLOOKUP`, `SORT`, `SEQUENCE`); tránh hàm volatile (`INDIRECT`, `OFFSET`).
- Công thức ngắn, dễ đọc; logic phức tạp tách ra ô phụ.
- Tham chiếu ô thay vì số "thần kỳ" (`=H6*(1+$B$3)` thay vì `=H6*1.04`); dùng `$` đúng chỗ để copy công thức không lệch.
- Chữ bắt đầu bằng `=` mà không phải công thức: thêm dấu `'` ở đầu.
- Tránh `#REF!`, `#DIV/0!` (bọc `IF(B2=0,"",A2/B2)`), `#VALUE!`, `#N/A`, `#NAME?`; kiểm tra dải lệch một dòng và tham
  chiếu vòng.

## Định dạng bảng mới

- Số dùng number format phù hợp: số nguyên `#,##0`, số thập phân `#,##0.0`, tỉ lệ `0.0%` (ô chứa 0.25 = 25%).
- Ngày là `datetime.date`/`datetime.datetime` với `number_format = "dd/mm/yyyy"` (hoặc `"dd/mm/yyyy hh:mm"`), không
  phải chuỗi.
- Mã (mã sản phẩm, mã khu vực, số điện thoại…) là chữ: ghi dạng chuỗi để Excel không bỏ số 0 đầu.
- Header khác biệt với dữ liệu (đậm, nền nhạt); cột số căn phải, cột chữ căn trái.
- Freeze dòng header (`ws.freeze_panes = "A2"` hoặc dưới tiêu đề), bật filter (`ws.auto_filter.ref = ws.dimensions`).
- Độ rộng cột vừa nội dung (ước theo độ dài chữ dài nhất, giới hạn khoảng 10–50); chữ dài thì `wrap_text`.
- Dùng màu nền, viền, gộp ô có chủ đích và tiết chế; không kẻ viền quanh mọi ô.
- Để một dòng trống giữa các khối; tổng là tổng đơn giản của các ô phía trên.
- Không dùng tính năng data table (`=TABLE`).

## Quy ước màu (khi requester không có quy định)

- Xanh dương: số nhập tay/giả định; đen: công thức và giá trị suy ra; xanh lá: giá trị lấy từ sheet khác/nguồn khác;
  cam: cần xem lại; đỏ nhạt: lỗi hoặc cờ cảnh báo.

## Sửa file có sẵn

- Giữ nguyên định dạng và style đang có; ô mới điền khớp style ô bên cạnh.
- Không đổi bố cục trừ khi requester yêu cầu thiết kế lại. Điền vào mẫu thì theo skill `filling-document-templates`.

## Nguồn và trích dẫn

- Sheet cuối "Nguồn và giả định" (hai cột: Mục, Nội dung): Mốc dữ liệu, Nguồn đã dùng, Giả định, Phần chưa xác minh,
  Trạng thái (mặc định Dự thảo; hoặc nhãn theo quy ước của requester).
- Bảng gồm nhiều mục từ nhiều nguồn: thêm cột "Nguồn" ở mỗi dòng (tên nguồn đọc được, không phải ID nội bộ).
- Số nhập tay/giả định quan trọng: ghi nguồn bằng comment của ô (`openpyxl.comments.Comment`).
