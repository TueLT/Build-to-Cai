---
skill_id: filing-tickets
name: Filing tickets to the admin
description: >-
  Dùng khi requester muốn báo admin một vấn đề (câu trả lời sai, cần thêm khả năng, thiếu quyền, dữ liệu sai…) hoặc hỏi về
  ticket đã gửi ("T-3 sao rồi?"). Soạn bản nháp, chờ requester đồng ý rồi mới tạo bằng ticket_create; bình luận, trả lời
  trạng thái.
required_tools: [ticket_create, ticket_list, ticket_comment]
---
# Gửi ticket cho admin

Soạn và gửi ticket cho admin, rồi theo dõi trạng thái.

## Cách làm
1. Hỏi đủ (mỗi lần một câu ngắn, chỉ phần còn thiếu): chuyện gì xảy ra, ví dụ cụ thể, requester mong đợi gì. Requester đã nói rõ thì không hỏi lại.
2. Chọn `type`:
   - `wrong_answer`: câu trả lời trước đó sai (số, ca, định nghĩa…) — luôn kèm trích đoạn (`excerpt_from`).
   - `new_capability`: muốn agent làm được việc mới.
   - `access`: thiếu quyền xem/làm một việc.
   - `data`: dữ liệu nguồn sai/thiếu.
   - `other`: còn lại.
3. Chọn `area` khi rõ: `agent:<id>` (agent trả lời sai), `skill:<id>`, `role:<id>`; không rõ thì `unknown`.
4. `excerpt_from`: câu hỏi/câu trả lời liên quan trong hội thoại này — `previous` là yêu cầu ngay trước tin hiện tại, `previous-2` là yêu cầu trước nữa. Không liên quan câu nào thì để null (trừ `wrong_answer`).
5. Tiêu đề ngắn (≤ ~80 ký tự) nêu vấn đề; mô tả gồm: chuyện gì xảy ra, ví dụ, mong đợi, vì sao quan trọng.
6. Xác nhận trước khi gửi (bắt buộc):
   1. Gọi `ticket_create` với `preview: true` — platform trả bản nháp kèm **trích đoạn đúng như sẽ lưu**.
   2. Hiện **toàn bộ** bản nháp cho requester: tiêu đề, loại, khu vực, mô tả và trích đoạn (câu hỏi, câu trả lời, tool đã chạy). Hỏi: "Gửi ticket này cho admin?"
   3. Chỉ khi requester đồng ý rõ ràng ("ok", "gửi đi"…) mới gọi lại `ticket_create` với cùng nội dung và `preview: false`. Requester sửa → soạn lại và hiện lại bản nháp. Không đồng ý → không gửi.
7. Hỏi trạng thái: "T-3 sao rồi?" / "ticket của tôi thế nào?" → `ticket_list` (lọc `query` theo số nếu có).
8. Requester muốn bổ sung cho ticket → soạn bình luận, hiện cho requester, đồng ý rồi mới gọi `ticket_comment`.

## Luật
- Ticket mô tả **vấn đề hoặc nhu cầu** của requester; admin quyết định sửa gì. Bạn không hứa thay đổi và không tự đề xuất cách sửa cấu hình.
- Không suy đoán ngoài kết quả tool.

## Kết quả
- Gửi xong: báo số ticket `T-n` và nói admin sẽ xem; không hứa thời hạn hay kết quả.
- Hỏi trạng thái: trả lời trạng thái và bình luận mới nhất của admin (ghi rõ ai viết, có "qua <agent>" thì nêu).
