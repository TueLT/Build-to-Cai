# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **Lãnh đạo xem demo (ưu tiên khi đổi giao diện, xác nhận 14/10/2026):** xem cAI trong buổi trình diễn; cần hiểu ngay
  "con người và agent làm việc như đồng nghiệp" từ màn đầu tiên.
- **Người dùng nghiệp vụ hằng ngày:** người trong org chạy theo một Template (Template thật hiện có: `green_sm_fleet` —
  quản lý đội xe, trưởng xưởng kỹ thuật, tổng giám đốc vận hành, quản trị org). Giao việc cho agent, trả lời agent khi
  được hỏi, duyệt kế hoạch/effect, theo dõi công việc.
- **Admin của org:** cấu hình Template, role, agent; xử lý ticket.

## Product Purpose

cAI là platform nơi con người và agent là đồng nghiệp: dùng chung một mô hình thành viên, một sơ đồ tổ chức, một cơ chế
giao việc (assignment) và các bề mặt workspace. Mỗi org/use case là một Template (chỉ cấu hình); core không chứa code
riêng của kịch bản nào.

## Positioning

Agent không phải chatbot đứng ngoài: agent là thành viên có vị trí, tuyến báo cáo, người giám sát; giao việc hai chiều
người ↔ agent; agent giao việc lồng nhau cho agent khác và việc đó hiện ra cho người thấy. Chỉ con người phê duyệt;
quyền của một run = requester ∩ agent ∩ task.

## Operating Context

- Màn chính: Trang chính (widget), Cuộc trò chuyện (chat riêng với agent và phòng nhóm người + agent), Công việc,
  Thành viên (người và agent, sơ đồ phân cấp), Tickets, Cài đặt; admin có Tổng quan, Quản trị, Template.
- Luồng đặc trưng: giao việc → agent lập kế hoạch → (chờ duyệt) → chạy, giao việc con cho agent khác → hỏi người khi
  thiếu thông tin → kết quả kèm nguồn. Cập nhật trực tiếp qua SSE.
- Song ngữ vi/en; giao diện sáng/tối theo hệ thống hoặc chọn trong Cài đặt.

## Capabilities and Constraints

- Stack: React + TypeScript + Vite + Tailwind; không thêm lint/format.
- Dữ liệu demo là tổng hợp; không dùng dữ liệu công ty hay người thật.
- UX hiện tại được coi là ổn (user, 14/10/2026); đổi giao diện không được làm hỏng luồng, quyền hay trạng thái đang có.

## Brand Commitments

- Giữ mascot pixel nhiều màu của từng agent (`CaiMascot`, `lib/caiMascotSprite.ts`).
- Logo cAI Workspace 04 "Lời nói" (chữ C bong bóng thoại + chấm `--blue`, thay "Signature c" 20/10/2026): component `CaiWorkspaceLogo` (lockup / mark / wordmark, chữ theo
  `currentColor`, chữ c của "Workspace" một nét liền cùng màu chữ; điểm màu duy nhất là chấm), bản tĩnh ở `public/brand/`, favicon và icon app ở `public/`.
- Giữ font hệ thống theo ADR 015 (SF Pro trên macOS/iOS, Segoe UI Variable trên Windows; mono JetBrains Mono).
- Bố cục điều hướng hiện tại (sidebar trái + nội dung + panel phải) **không** bắt buộc giữ.
- Hướng hình ảnh (user chọn 14/10/2026, sau hai lượt chia lại): chuẩn ngành làm ở mức hoàn thiện cao, không ẩn dụ
  riêng. Thước đo: app của Apple trên macOS 26 (khung kính nổi), Linear (độ sắc, mật độ), Slack (hội thoại và phòng),
  Claude/ChatGPT (khung chat làm chủ màn).

## Evidence on Hand

- Template `templates/green_sm_fleet`, người demo `configs/environments/local/people-green-sm.yaml`.
- Không có số liệu khách hàng, testimonial hay benchmark; không được bịa.

## Product Principles

1. Con người và agent là đồng nghiệp ngang hàng trên giao diện: cùng danh bạ, cùng cách giao việc, cùng bề mặt.
2. Con người luôn là người quyết định: mọi chỗ chờ duyệt/chờ trả lời phải nổi rõ.
3. Thấy được agent đang làm gì: việc lồng nhau, tiến độ, nguồn phải minh bạch, không phải hộp đen.
4. Platform trước, vertical sau: giao diện không gắn với một nghiệp vụ cụ thể.
