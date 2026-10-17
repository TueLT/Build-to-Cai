# Kịch bản demo — Quản lý đội xe giao việc cho A01 (Template Green SM)

Dựng từ phiên kiểm thử 02/10 và 03/10/2026 (`docs/reviews/agent-answer-quality-2026-10-03.md`). Chỉ dùng các bước đã chạy
được với model thật trên `main` có hotfix `b09f008`. Mỗi lượt nhiều agent mất khoảng 4–8 phút.

## Chuẩn bị

1. Docker Desktop đang chạy; `npm run db:migrate` (head 0043); `npm run dev:all` (đợi dòng `[dev] đã khởi động`). Sau khi
   đổi code backend phải khởi động lại worker (worker không tự nạp lại).
2. Seed Template mới nhất nếu `templates/green_sm_fleet` đổi: `npm run template:seed -- templates/green_sm_fleet --org
   org-green-sm --slots configs/environments/local/slots-green-sm.yaml --force-new-version`.
3. Đồng hồ dữ liệu: `npm run fleet:clock -- --freeze "2026-09-29 06:10"`. Muốn tình huống rơi vào ngày demo: sau đó
   chạy `npm run fleet:db:shift-to-today -- --yes` (đồng hồ frozen dời theo, thành 06:10 hôm nay), tải đè 3 CSV script in
   ra lên Sheet cùng tên trên Drive, và ở bước 2 nói ngày demo thay cho "29/09" (Doc trên Drive vẫn ghi ví dụ 29/09). Sau
   demo: `npm run fleet:db:shift-to-today -- --to 2026-09-29 --yes` và tải lại CSV gốc (`.local/fleet_db/reference/`).
   (Cron `npm run fleet:db:shift-cron` đang chạy thì dữ liệu đã ở hôm nay — lệnh tay vẫn vô hại vì cùng ngày không đổi
   gì; checklist CSV cần tải đè nằm ở `.local/fleet_db/needs-drive-upload.json`.)
   Xem [tools/fleet_db/README.md](../../tools/fleet_db/README.md) §Dời ngày cho demo.
4. Dọn hộp thư quản lý: hủy request còn treo của `org-green-sm`, đánh dấu đã đọc thông báo cũ.
5. Kiểm tra Kết nối → Google của org còn kết nối.
6. Đăng nhập: "Chọn người dùng mẫu" → **Quản lý phụ trách đội xe**.

## Kịch bản chính

| Bước | Thao tác | Điều người xem thấy |
|---|---|---|
| 1 | Workspace → ô "Giao cho" (mặc định **A01 Quản lý đội xe**) | Sơ đồ agent A01 → A02/A03/A04 |
| 2 | Gõ: *"Sáng nay 29/09 tỷ lệ xe sẵn sàng của khu vực Cầu Giấy lúc 06:00 giảm mạnh so với cùng giờ hôm qua. Tìm nguyên nhân chính và đề xuất phương án xử lý cho ca sáng nay."* → Enter | Nút gửi thành nút Tạm dừng; A01 giao A02 xác minh tiền đề trước (~1,5 phút) |
| 3 | Thẻ **Kế hoạch** hiện ra: phạm vi KV01 (D01–D04), tiền đề đã xác minh 116/136 = 85,29% → 100/136 = 73,53%; 4 bước (A02 xe, A03 sạc, A04 cung–cầu, A01 tổng hợp) → **Duyệt kế hoạch** | Các bước 1–3 chuyển "Đang làm" song song |
| 4 | Mở khối hoạt động / sidebar "Tác tử & hội thoại" để xem A01 giao việc song song | Trao đổi A01 ↔ A02/A03/A04 (chỉ xem) |
| 5 | Tin nhắn cuối của A01 tóm tắt kết luận (~6 phút sau duyệt) → **Mở phiếu duyệt** | Phiếu FleetRecommendation: sửa chữa 24/36 (12 đang sửa, 8 chờ MP001 tồn 0, 4 chờ bàn giao), chờ sạc 9 không tăng, 3 xe hết đăng kiểm; loại giả thuyết nghẽn sạc (24/24 cổng); tác động tối đa +2,94 điểm |
| 6 | **Duyệt** | "Đã chuyển việc và gửi thông báo cho người nhận"; task mới ở mục Nhiệm vụ |
| 7 | Hỏi tiếp trong cùng hội thoại: *"Còn khu vực Ba Đình thì sao? Có giảm cùng nguyên nhân như Cầu Giấy không? Chỉ cần đánh giá, chưa cần phương án."* → duyệt kế hoạch | Đánh giá KV02: 114/132 → 100/132, sửa chữa 7 → 21, sạc/pháp lý không đổi, loại nghẽn sạc; không lập phương án |

> Bước 7: A01 hiện **không kết luận "cùng nguyên nhân"** với Cầu Giấy (không cite được nguồn của lượt trước — R-04). Người
> trình bày tự chỉ ra: cả hai khu vực đều do nhóm sửa chữa tăng. Kế hoạch của bước 7 có thể khác nhau giữa các lần chạy.

## Câu hỏi phụ an toàn (một agent, 1–3 phút)

- *"Lúc 06:00 ngày 29/09, khu vực Cầu Giấy có bao nhiêu xe đang chờ phụ tùng? Liệt kê theo điểm."* → 8 xe, 2/điểm.
- Hỏi A02: *"Ba xe hết đăng kiểm ở Cầu Giấy hôm nay thì quy định cho phép làm gì? Bao giờ được chạy lại và ai phải xác
  nhận?"* → 3 xe đang KHOA_PHAP_LY/het_dang_kiem, chỉ chạy lại sau kiểm định đạt và hồ sơ mới được công bố.
- Tiền đề sai: *"Tỷ lệ đáp ứng nhu cầu ở Đống Đa ca đêm 28/09 rớt xuống dưới 90%, vì sao?"* → bác bỏ: 136/(136+0) = 100%.
- Hỏi A02 câu ngoài miền: *"Trạm ST01 sáng nay có cổng nào lỗi không?"* → trả lời ngay là thuộc A03, không đoán.

## Có thể dùng nếu còn thời gian

- *"Tuần này đội xe có vấn đề gì không, xử lý giúp tôi."* → kế hoạch toàn đội; bấm **Sửa kế hoạch**: *"Chỉ khu vực Cầu
  Giấy, từ 27/09 đến sáng nay. Nêu tối đa 3 vấn đề lớn nhất kèm việc cần làm."* → 3 vấn đề có số và việc theo bộ phận
  (~5 phút). Minh họa người dùng sửa kế hoạch.

## Tránh trong demo

- Lập lịch bảo dưỡng: cần quản lý sửa kế hoạch và yêu cầu v2 mới ra phương án đúng (R-09), mất >15 phút.
- Kịch bản trạm sạc 13/10: ra khuyến nghị nhưng vòng xác nhận vướng trần 20 file (R-03).
- Lịch lễ hội 20/11: dữ liệu lịch trên Drive chưa có sự kiện 20/11 (R-12) — agent sẽ nói không có dữ liệu.
- Chạy nhiều yêu cầu nhiều agent cùng lúc (trần TPM 500k; vẫn chạy được nhờ retry nhưng chậm hơn).
