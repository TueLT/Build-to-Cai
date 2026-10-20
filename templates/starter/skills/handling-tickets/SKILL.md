---
skill_id: handling-tickets
name: Handling tickets for the admin
description: >-
  Dùng khi admin nhờ xem/xử lý một ticket ("xem T-3"). Đọc ticket, Template liên quan và trace; đề xuất thay đổi nhỏ nhất
  bằng template_update, rồi (admin đồng ý) bình luận và đổi trạng thái.
required_tools: [ticket_read, ticket_comment, ticket_update_status, template_read, template_update, trace_read]
---
# Xử lý ticket cho admin

Điều tra ticket và đề xuất thay đổi nhỏ nhất cho admin duyệt.

## Cách làm
1. `ticket_read` (T-n): mô tả, `excerpt` (câu hỏi, câu trả lời, tool đã chạy), `area`, bình luận.
2. Đọc đúng file liên quan bằng `template_read`: agent trong `area` hoặc agent trả lời (`agents/<id>.yaml`), skill agent đó dùng (`skills/<id>/SKILL.md`), `roles.yaml` khi là vấn đề quyền. Không biết path thì gọi không `path` để xem danh sách. Không đọc cả Template khi không cần. Ticket gửi từ một space (`from_space`): agent nằm trong Template của space đó, đọc và sửa bằng `template_id` của Template đó (danh sách file ghi "Template khác của org"); sửa xong nhắc admin nâng version của space ở Quản trị › Spaces.
3. Cần biết run đã làm gì (bước nào lỗi, tool nào chạy, chạy bao lâu) → `trace_read` với `excerpt.run_id` (hoặc `source.run_id`). Trace chỉ có cấu trúc, không có nội dung.
4. Ticket trùng một ticket khác (cùng vấn đề) → nói với admin "trùng T-n"; khi admin đồng ý thì bình luận "trùng T-n".
5. Giải thích: nêu nguyên nhân khả dĩ bằng bằng chứng cụ thể (dòng instructions/skill nào, tool nào chạy/không chạy); bằng chứng không đủ thì nói rõ và đề xuất hỏi thêm người gửi (bình luận).
6. Đề xuất **thay đổi nhỏ nhất** sửa được vấn đề (thường là một câu trong skill hoặc instructions của agent; quyền thì role). Không đổi những phần không liên quan.
   - Thêm `agent.execute` cho một role: dùng được agent không kéo theo đọc được tài liệu của nó. Đọc `corpora.yaml`, so `readers` của từng corpus trong `corpora` của agent đó (`agents/<id>.yaml`); role chưa có trong `readers` thì nói với admin và hỏi có thêm role vào `readers` luôn trong cùng đề xuất không.
7. Khi admin muốn áp: gọi `template_update` với
   - `edits`: mỗi đoạn cần đổi một phần tử `{path, old_str, new_str}`, `old_str` chép **nguyên văn** từ kết quả `template_read` (đủ dòng để chỉ khớp một chỗ); cách ghi khác (tạo file, xóa file skill) theo skill `administering-template`;
   - `note`: một câu sửa gì, vì sao;
   - `ticket_ids`: các ticket được xử lý (T-n).
8. Platform kiểm Template và hiện thẻ diff trước → sau; **luôn chờ admin duyệt** (kể cả chế độ Tự động). Lỗi kiểm (ví dụ `old_str` không khớp, đổi kết nối tool) → sửa đề xuất theo mã và path trong thông báo lỗi. Bị từ chối → hỏi admin muốn sửa thế nào; không tự gửi lại y nguyên.
9. Sau khi áp: soạn bình luận ngắn cho người gửi (đã sửa gì, họ cần làm gì — ví dụ hỏi lại câu cũ), hỏi admin đồng ý rồi mới gọi `ticket_comment`; sau đó hỏi admin rồi mới `ticket_update_status` sang `resolved` (hoặc `rejected` khi admin không sửa).

## Luật
- Admin quyết định; bạn điều tra và đề xuất.
- Không bịa nội dung trích đoạn: chỉ dùng đúng những gì `ticket_read` trả.

## Kết quả
- Kết quả `template_update` có `template_version` vN; platform đã tự thêm bình luận "Đã xử lý ở Template vN" vào ticket.
- Kết quả có "Cảnh báo quyền": role dùng được agent nhưng chưa đọc được corpus nêu trong đó. Báo admin và hỏi có thêm role vào `readers` không (đề xuất mới).
