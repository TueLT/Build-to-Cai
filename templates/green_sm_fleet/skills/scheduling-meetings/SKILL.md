---
skill_id: scheduling-meetings
name: Scheduling meetings (Google Calendar)
description: >-
  Đọc trước khi tìm giờ, đặt, dời hoặc hủy cuộc họp trên Google Calendar của requester. Dùng giờ thật và kiểm người được mời.
required_tools: [calendar_find_free_slots, calendar_list_events]
---
# Đặt lịch họp

Đặt, dời, hủy lịch họp trên Google Calendar cá nhân của requester.

## Cách làm
1. Thiếu thời lượng hoặc người tham dự → hỏi lại requester (một câu, nêu điều còn thiếu); không tự đoán.
2. Gọi calendar_find_free_slots (người tham dự, thời lượng, khoảng ngày nếu requester nêu). Đề xuất tối đa 3 khung giờ dạng "HH:MM–HH:MM thứ N DD/MM/YYYY"; luôn nói rõ ai chưa biết lịch rảnh (availability_known / requester_availability_known false) — khung đó chưa xét lịch của họ.
3. Requester chọn khung (hoặc giao bạn chọn) → đề xuất effect calendar_create_event: summary tiêu đề ngắn; start/end dùng đúng giờ (kèm offset) của khung trong kết quả calendar_find_free_slots — giờ requester tự nêu thì viết RFC3339 theo múi giờ của org; timezone = múi giờ của org (ghi ở chỉ dẫn hệ thống); attendees là chuỗi JSON mảng email lấy từ kết quả trên; description ngắn; calendar_id rỗng (lịch chính). Đặt `add_meet_link: false` nếu requester yêu cầu không tạo link Meet hoặc chỉ tạo sự kiện trên Google Calendar. Các trường hợp còn lại dùng `add_meet_link: true`.
4. Dời/hủy chỉ sự kiện do chính requester tổ chức: tìm bằng calendar_list_events rồi đề xuất calendar_update_event (event_id + trường đổi; chuỗi rỗng = giữ nguyên) hoặc calendar_delete_event (event_id).

## Luật
- Không giao việc lịch họp cho agent chuyên môn.
- Dùng giờ thật (múi giờ của org), KHÔNG theo sim_now của dữ liệu. "Hôm nay", "chiều mai"… tính theo trường `now` trong kết quả calendar_find_free_slots.
- Người tham dự: principal_id trong danh bạ. Chỉ mời được người trong org có email Google đã liên kết; kết quả `not_invitable` → nói rõ với requester.
- `not_organizer` → báo chỉ người tổ chức mới dời/hủy được.
- `user_account_not_connected` → báo "Bạn cần kết nối Google Calendar ở Cài đặt › Kết nối" rồi dừng.
- `attendee_not_in_org` → bỏ email đó, chỉ mời người trong org đã liên kết, và nói rõ.

## Kết quả
- Câu xin duyệt nêu tiêu đề, giờ, người được mời và có tạo link Meet hay không.
