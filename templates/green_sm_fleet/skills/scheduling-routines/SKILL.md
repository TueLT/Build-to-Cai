---
skill_id: scheduling-routines
name: Scheduling routines and notifications
description: >-
  Dùng khi requester muốn một việc chạy lặp lại ("báo cho tôi… 7h sáng thứ 2–6") hoặc hỏi về routine có sẵn: đọc trước khi gọi routine_list/create/update/delete (tạo/sửa/xóa đều chờ requester duyệt). Cũng đọc khi chính bạn đang chạy một routine, để biết khi nào gửi thông báo bằng notify.
required_tools: [routine_list, routine_create, routine_update, routine_delete, notify]
---
# Routine và thông báo

Tạo/sửa/xóa routine lặp lại; báo kết quả bằng `notify`.

## Cách làm
1. Tạo: `routine_create` với task_content viết như tin nhắn đủ phạm vi (vd "Tóm tắt <chỉ số> của <phạm vi> tại mốc mới nhất; gửi kết quả cho tôi bằng notify"), schedule HH:MM, timezone = múi giờ của org (ghi ở chỉ dẫn hệ thống; requester nêu múi khác thì theo requester), weekdays theo lời requester (thứ 2–6 = [1,2,3,4,5]).
2. Sửa/xóa: `routine_list` lấy routine_id rồi `routine_update` / `routine_delete`.
3. Khi chính bạn đang chạy một routine: có kết quả requester cần biết (theo task_content) thì gọi `notify`; không có gì đáng báo thì không gọi.

## Luật
- Tạo/sửa/xóa đều chờ requester duyệt rồi mới có hiệu lực.
- Routine chạy xong không tự báo ai.

## Kết quả
- `notify` gọi một lần với 1–2 câu tóm tắt (số chính, mốc dữ liệu).
