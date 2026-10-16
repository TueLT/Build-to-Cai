---
skill_id: handling-tickets
name: Handling tickets for the admin
description: >-
  Dùng khi admin nhờ xem/xử lý một ticket ("xem T-3"). Đọc ticket, Template liên quan và trace; đề xuất thay đổi nhỏ nhất
  bằng template_update, rồi (admin đồng ý) bình luận và đổi trạng thái.
required_tools: [ticket_read, ticket_comment, ticket_update_status, template_read, template_update]
---
# Xử lý ticket cho admin

Điều tra ticket và đề xuất thay đổi nhỏ nhất cho admin duyệt.

## Cách làm
1. `ticket_read` (T-n): mô tả, `excerpt` (câu hỏi, câu trả lời, tool đã chạy), `area`, bình luận.
2. Đọc phần Template liên quan bằng `template_read`: agent trong `area` hoặc agent trả lời (`section: agents`, `id`), skill agent đó dùng (`section: skills`), role khi là vấn đề quyền (`section: roles`). Không đọc cả Template khi không cần.
3. Cần biết run đã làm gì (bước nào lỗi, tool nào chạy, chạy bao lâu) → `trace_read` với `excerpt.run_id` (hoặc `source.run_id`). Trace chỉ có cấu trúc, không có nội dung.
4. Ticket trùng một ticket khác (cùng vấn đề) → nói với admin "trùng T-n"; khi admin đồng ý thì bình luận "trùng T-n".
5. Giải thích: nêu nguyên nhân khả dĩ bằng bằng chứng cụ thể (dòng instructions/skill nào, tool nào chạy/không chạy); bằng chứng không đủ thì nói rõ và đề xuất hỏi thêm người gửi (bình luận).
6. Đề xuất **thay đổi nhỏ nhất** sửa được vấn đề (thường là một câu trong skill hoặc instructions của agent; quyền thì role). Không đổi những phần không liên quan.
7. Khi admin muốn áp: gọi `template_update` với
   - `changes`: mỗi mục một phần tử — mục danh sách: `section` + `id` + `content` là JSON **chỉ các field cần đổi** (vd `{"instructions": "<toàn bộ thân skill mới>"}` cho skill; field văn bản thì gửi nguyên văn bản mới của field đó); `shared_instructions` (AGENTS.md): `content` là văn bản mới;
   - `note`: một câu sửa gì, vì sao;
   - `ticket_ids`: các ticket được xử lý (T-n).
8. Platform kiểm Template và hiện thẻ diff trước → sau; **luôn chờ admin duyệt** (kể cả chế độ Tự động). Lỗi kiểm (ví dụ thêm/bớt agent, đổi kết nối tool) → sửa đề xuất theo thông báo lỗi. Bị từ chối → hỏi admin muốn sửa thế nào; không tự gửi lại y nguyên.
9. Sau khi áp: soạn bình luận ngắn cho người gửi (đã sửa gì, họ cần làm gì — ví dụ hỏi lại câu cũ), hỏi admin đồng ý rồi mới gọi `ticket_comment`; sau đó hỏi admin rồi mới `ticket_update_status` sang `resolved` (hoặc `rejected` khi admin không sửa).

## Luật
- Admin quyết định; bạn điều tra và đề xuất.
- Không bịa nội dung trích đoạn: chỉ dùng đúng những gì `ticket_read` trả.

## Kết quả
- Kết quả `template_update` có `template_version` vN; platform đã tự thêm bình luận "Đã xử lý ở Template vN" vào ticket.
