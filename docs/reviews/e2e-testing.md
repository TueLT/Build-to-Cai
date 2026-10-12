# Tính năng cần test E2E trước khi bàn giao

## Chat với agent

- [ ]  Hỏi đáp với A01, A01 giao việc cho A02/A03/A04
- [ ]  Kế hoạch + thẻ bước (duyệt, sửa rồi duyệt, từ chối có lý do), chạy song song
- [ ]  Chế độ duyệt Tự động / Duyệt kế hoạch (chip ở khung soạn, Cài đặt)
- [ ]  Luồng việc agent con: mở inline / toàn trang, điều hướng, dừng, nhắn tiếp khi xong
- [ ]  Khung bên phải: Tiến độ / Kết quả / Ngữ cảnh
- [ ]  Điều hướng, dừng, tạm dừng (Esc) rồi tiếp tục, hủy yêu cầu đang chờ
- [ ]  Nhiều việc song song, `#n`, thẻ việc ghim, yêu cầu xếp hàng
- [ ]  Nối việc trước, nhắn việc đang chạy qua A01
- [ ]  Agent hỏi lại requester (trả lời nhanh, gửi thành yêu cầu mới), xin quyền truy cập
- [ ]  Đính kèm file (CSV, XLSX, TXT, MD, JSON, PNG, JPG), danh sách file hội thoại
- [ ]  `@` nhắc agent/người, `/` chọn skill
- [ ]  Trace (dòng gộp, bấm xem chi tiết, code chạy trong sandbox), menu chi tiết lượt
- [ ]  Xuất file (docx/pptx/xlsx) và thẻ tải xuống; copy / tải câu trả lời `.md`
- [ ]  Tóm tắt lịch sử dài
- [ ]  Routine: tạo qua chat (thẻ duyệt), danh sách, sửa, bật/tắt, chạy ngay; thông báo
- [ ]  Memory: ghi nhớ qua chat, xem/sửa/xóa ở panel memory (kho chung / riêng)
- [ ]  Ticket qua chat (A01 tạo, hỏi trạng thái)
- [ ]  Thẻ duyệt: kế hoạch, giao việc cho người, ghi Sheet (diff trước/sau), lịch họp, routine, cảnh báo đầu ca;
  ghi chú tự duyệt ("Xem lý do")
- [ ]  Thông báo lỗi: yêu cầu thất bại, provider lỗi, kết quả một phần

## Phòng chat

- [ ]  Tất cả những tính năng trong chat với agent
- [ ]  Chat giữa người, `@agent`, `#n` trong phòng
- [ ]  Thanh phòng (người, agent, việc đang chạy), lọc theo người, đang gõ
- [ ]  Câu trả lời riêng tư (nguồn người khác không đọc được): chia sẻ vào phòng / giữ riêng
- [ ]  Agent hỏi thành viên phòng (`ask_member`): trả lời thay, ngừng chờ

## Agent và thành viên

- [ ]  Trang Agents: sửa cấu hình (hồ sơ, hành vi, năng lực, màu), tạo agent, bật/tắt agent
- [ ]  Hồ sơ agent: giới thiệu, việc, routine, memory
- [ ]  Thành viên: danh bạ, thêm/sửa/xóa, gắn email Google, sơ đồ tổ chức, catalog Template

## Quản trị

- [ ]  Tổng quan (số đếm, biểu đồ 24h)
- [ ]  Template editor: form / YAML, lưu version mới, lịch sử, so sánh version, thêm/khóa/tắt agent
- [ ]  Runs & queue, dead letter, trace dialog
- [ ]  Trace (LangSmith): monitor, cây / timeline
- [ ]  Approvals, Connections (MCP), Audit
- [ ]  Role & quyền (lưu thành version Template mới)
- [ ]  Ticket: danh sách, tạo, bình luận, đổi trạng thái; Admin assistant xử lý + thẻ diff Template

## Cài đặt và chung

- [ ]  Đăng nhập: Google / người mẫu, đổi người, đăng xuất, thông báo nối Google Calendar
- [ ]  Cài đặt model và ngân sách, bật/tắt chế độ Tự động cho org
- [ ]  Connectors: kết nối/ngắt, OAuth, làm mới corpus từ Drive, tài khoản Google cá nhân (free/busy)
- [ ]  Chuông thông báo: mở đúng chỗ, đánh dấu đã đọc
- [ ]  Stream trực tiếp, fallback polling khi mất kết nối, tải lại trang giữa chừng
- [ ]  Sidebar: hội thoại theo agent, ghim agent, phòng, thu gọn
