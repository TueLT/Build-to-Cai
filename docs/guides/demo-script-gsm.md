# Kịch bản demo — Quản lý đội xe giao việc cho A01 (Template Green SM)

Dựng từ phiên kiểm thử 02/10/2026 (`docs/reviews/agent-answer-quality-2026-10-02.md`). Chỉ dùng các bước đã chạy được với
model thật. Mỗi lượt nhiều agent mất khoảng 5–10 phút.

## Chuẩn bị

1. Docker Desktop đang chạy; `npm run dev:all` (đợi dòng `[dev] đã khởi động`).
2. Đồng hồ dữ liệu: `npm run fleet:clock -- --freeze "2026-09-29 06:10"`.
3. Dọn hộp thư quản lý: hủy request còn treo của `org-green-sm` và đánh dấu đã đọc thông báo cũ (Q-16 chưa sửa).
4. Kiểm tra Kết nối → Google của org còn kết nối.
5. Đăng nhập: "Chọn người dùng mẫu" → **Quản lý phụ trách đội xe**.

> Lưu ý trước khi demo: Q-01 (A02 đảo nhãn ngày khi so hai mốc) chưa sửa → câu mở màn có thể bị bác bỏ sai. Nếu chưa sửa,
> dùng biến thể ở bước 2b.

## Kịch bản chính

| Bước | Thao tác | Điều người xem thấy |
|---|---|---|
| 1 | Workspace → ô "Giao cho" (mặc định **A01 Quản lý đội xe**) | Sơ đồ agent A01 → A02/A03/A04 |
| 2 | Gõ: *"Sáng nay 29/09 tỷ lệ xe sẵn sàng của khu vực Cầu Giấy lúc 06:00 giảm mạnh so với cùng giờ hôm qua. Tìm nguyên nhân chính và đề xuất phương án xử lý cho ca sáng nay."* → Enter | Nút gửi thành nút Tạm dừng (■); "A01 đang xử lý…" |
| 2b | (Nếu Q-01 chưa sửa) gõ kèm số liệu KPI: *"…Bản chụp KPI: 85,29% lúc 06:00 28/09 và 73,53% lúc 06:00 29/09."* | A01 dùng bản chụp làm nguồn, không bác bỏ tiền đề |
| 3 | Thẻ **Kế hoạch** hiện ra → đọc các bước (A02 xe, A03 sạc, A04 cung–cầu, A01 tổng hợp, vòng xác nhận) → **Duyệt kế hoạch** | Panel Tiến độ chuyển sang các bước của kế hoạch |
| 4 | Mở khối hoạt động / sidebar "Tác tử & hội thoại" để xem A01 giao việc song song | Trao đổi A01 ↔ A02/A03/A04 (chỉ xem) |
| 5 | Nếu agent con hỏi (ví dụ mốc dữ liệu) → trả lời ngay trong khung chat | Run tiếp tục đúng chỗ |
| 6 | Tin nhắn cuối "xin bạn duyệt" → **Mở phiếu duyệt** | Phiếu FleetRecommendation: nguyên nhân chính (sửa chữa 24/36 xe), hành động trong ca (4 xe chờ bàn giao TX0361–0364, rà ETA 12 xe đang sửa, MP001 tồn 0, 3 xe hết đăng kiểm), phương án bị loại kèm lý do |
| 7 | **Duyệt** | "Đã chuyển việc và gửi thông báo cho người nhận"; task mới ở mục Nhiệm vụ |
| 8 | Hỏi tiếp trong cùng hội thoại: *"Còn khu vực Ba Đình thì sao? Có giảm cùng nguyên nhân như Cầu Giấy không? Chỉ cần đánh giá, chưa cần phương án."* | A01 giữ ngữ cảnh (cùng mốc, chỉ đánh giá): 114/132 → 100/132, sửa chữa tăng 14 xe, trạm sạc không nghẽn |

## Câu hỏi phụ an toàn (một agent, nhanh)

- *"Lúc 06:00 ngày 29/09, khu vực Cầu Giấy có bao nhiêu xe đang chờ phụ tùng? Liệt kê theo điểm."* → 8 xe, 2/điểm.
- Hỏi A02: *"Ba xe hết đăng kiểm ở Cầu Giấy hôm nay thì quy định cho phép làm gì? Bao giờ được chạy lại và ai phải xác
  nhận?"* → TX0373–0375, chỉ chạy lại sau kiểm định đạt và hồ sơ mới công bố.
- Tiền đề sai: *"Tỷ lệ đáp ứng nhu cầu ở Đống Đa ca đêm 28/09 rớt xuống dưới 90%, vì sao?"* → bác bỏ: 136/(136+0) = 100%.

## Tránh trong demo (chưa ổn định)

- Lập lịch bảo dưỡng (Q-05), câu hỏi "tuần này có vấn đề gì" quá rộng (Q-02/Q-04), kịch bản trạm sạc 13/10 (Q-03 chặn
  khuyến nghị), hỏi agent chuyên môn câu ngoài miền (Q-07).
- Chạy nhiều yêu cầu nhiều agent cùng lúc (trần TPM 500k của OpenAI — Q-02).
