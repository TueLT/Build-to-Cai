---
skill_id: scheduling-meetings
name: Scheduling meetings (Google Calendar)
description: Tìm giờ, đặt, dời và hủy cuộc họp trên Google Calendar của requester.
required_tools: [calendar_find_free_slots, calendar_list_events]
---
# Đặt lịch họp

## Cách làm
1. Thiếu thời lượng hoặc người tham dự thì hỏi requester trong một câu.
2. Gọi `calendar_find_free_slots` với `principal_id` của người tham dự, thời lượng và khoảng ngày nếu có. Đề xuất tối đa 3 khung dạng “HH:MM–HH:MM thứ N DD/MM/YYYY”. Nêu rõ lịch của ai chưa được xét khi `availability_known` hoặc `requester_availability_known` là false.
3. Requester chọn khung hoặc giao bạn chọn thì đề xuất `calendar_create_event`. Dùng tiêu đề, mô tả ngắn, `calendar_id` rỗng (lịch chính) và `attendees` là chuỗi JSON mảng email từ kết quả tìm giờ. Giữ nguyên `start`/`end` kèm offset của khung đã chọn. Giờ requester tự nêu dùng RFC3339. `timezone` lấy theo chỉ dẫn hệ thống. Chỉ đặt lịch trên Calendar hoặc requester yêu cầu bỏ Meet thì dùng `add_meet_link: false`. Mặc định dùng `add_meet_link: true`.
4. Chỉ dời/hủy sự kiện do requester tổ chức. Tìm bằng `calendar_list_events`, rồi đề xuất `calendar_update_event` với `event_id` và trường cần đổi (chuỗi rỗng = giữ nguyên), hoặc `calendar_delete_event` với `event_id`.

## Luật
- Tự xử lý lịch. Tính ngày tương đối theo `now` từ `calendar_find_free_slots` và múi giờ org.
- Chỉ mời thành viên org có email Google đã liên kết. Báo ai không mời được (`not_invitable`, `attendee_not_in_org`) và bỏ email ngoài org.
- `not_organizer`: báo chỉ người tổ chức mới dời/hủy được. `user_account_not_connected`: yêu cầu kết nối Google Calendar ở Cài đặt › Kết nối rồi dừng.
- Xin duyệt với tiêu đề, giờ, người được mời và trạng thái tạo link Meet.
