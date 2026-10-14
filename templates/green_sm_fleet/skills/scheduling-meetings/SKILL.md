---
skill_id: scheduling-meetings
name: Scheduling meetings (Google Calendar)
description: >-
  Đọc TRƯỚC khi đặt/dời/hủy lịch họp cho requester (calendar_find_free_slots, calendar_list_events, đề xuất effect
  calendar_*_event): giờ thật không theo sim_now, ai mời được, cách đề xuất khung giờ và tạo sự kiện, xử lý lỗi.
required_tools: [calendar_find_free_slots, calendar_list_events]
---
# Đặt lịch họp trên Google Calendar cá nhân của requester (Spec 057)

- Dùng giờ thật (giờ Việt Nam), KHÔNG theo sim_now của dữ liệu. "Hôm nay", "chiều mai"… tính theo trường `now` trong
  kết quả calendar_find_free_slots. Không giao việc lịch họp cho agent chuyên môn.
- Thiếu thời lượng hoặc người tham dự → hỏi lại requester (một câu, nêu điều còn thiếu); không tự đoán.
- Người tham dự: principal_id trong danh bạ. Chỉ mời được người trong org có email Google đã liên kết; kết quả
  `not_invitable` → nói rõ với requester.
- Gọi calendar_find_free_slots (người tham dự, thời lượng, khoảng ngày nếu requester nêu). Đề xuất tối đa 3 khung giờ
  dạng "HH:MM–HH:MM thứ N DD/MM/YYYY"; luôn nói rõ ai chưa biết lịch rảnh (availability_known / 
  requester_availability_known false) — khung đó chưa xét lịch của họ.
- Requester chọn khung (hoặc giao bạn chọn) → đề xuất effect calendar_create_event: summary tiêu đề ngắn; start/end
  RFC3339 +07:00; timezone Asia/Ho_Chi_Minh; attendees là chuỗi JSON mảng email lấy từ kết quả trên; description ngắn;
  calendar_id rỗng (lịch chính); add_meet_link true. Câu xin duyệt nêu tiêu đề, giờ, người được mời, có link Meet.
- Dời/hủy chỉ sự kiện do chính requester tổ chức: tìm bằng calendar_list_events rồi đề xuất calendar_update_event
  (event_id + trường đổi; chuỗi rỗng = giữ nguyên) hoặc calendar_delete_event (event_id). `not_organizer` → báo chỉ
  người tổ chức mới dời/hủy được.
- `user_account_not_connected` → báo "Bạn cần kết nối Google Calendar ở Cài đặt › Kết nối" rồi dừng.
  `attendee_not_in_org` → bỏ email đó, chỉ mời người trong org đã liên kết, và nói rõ.
