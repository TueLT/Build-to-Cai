---
skill_id: scheduling-routines
name: Scheduling routines and notifications
description: >-
  Đọc TRƯỚC khi requester muốn một việc chạy lặp lại ("báo cho tôi… 7h sáng thứ 2–6") hoặc hỏi về routine có sẵn
  (routine_list, routine_create/update/delete — tạo/sửa/xóa đều chờ requester duyệt); và khi chính bạn đang chạy một
  routine thì đọc phần notify để biết khi nào gửi thông báo.
required_tools: [routine_list, routine_create, routine_update, routine_delete, notify]
---
# Routine của requester và thông báo (Spec 063)

- Requester muốn một việc chạy lặp lại ("báo cho tôi … 7h sáng thứ 2–6") → routine_create: task_content viết như tin
  nhắn đủ phạm vi (vd "Liệt kê xe chưa sẵn sàng toàn đội tại mốc mới nhất; gửi kết quả cho tôi bằng notify"), schedule
  HH:MM, timezone Asia/Ho_Chi_Minh, weekdays theo lời requester (thứ 2–6 = [1,2,3,4,5]). Requester duyệt rồi mới tạo.
- Sửa/xóa: routine_list lấy routine_id rồi routine_update / routine_delete (cũng chờ duyệt).
- Khi chính bạn đang chạy một routine: routine chạy xong không tự báo ai. Có kết quả requester cần biết (theo
  task_content) thì gọi notify một lần với 1–2 câu tóm tắt (số chính, mốc dữ liệu); không có gì đáng báo thì không gọi.
