# SPEC 011 — Màn hình FE cho platform

- Trạng thái: **Approved** — 25/09/2026. Project Lead giao chốt danh sách màn dựa trên FE hiện có (`dev_fe` @ 292541e).
- Owner: Project Lead; thực hiện trên nhánh `feat/platform-core`
- Quyết định nền: [ADR 009](../decisions/009-platform-first-scope-reset.md), [Spec 009](009-platform-core.md), [implementation platform core](../implementation/platform-core.md)

## Mục tiêu

- Nối FE vào API thật của platform và bỏ mọi màn mock.
- Người dùng làm được ba flow chính (§5) với hai Template mẫu `_sample`/`_sample_b`.
- E2E xanh. Đây là mục còn thiếu của cổng platform (ADR 009 §6).

## Ngoài phạm vi

- Group conversation (bước 7): ẩn mục "Group chats" ở sidebar.
- Màn admin gắn người vào role, SSO/Google login thật, editor Template không cần code, bố cục mobile.
- Nội dung kịch bản (GSM hay bất kỳ Template nghiệp vụ nào). Không thêm mock scenario.

## 1. Khung

Giữ khung hiện có:

- sidebar trái: điều hướng, danh sách hội thoại, chuyển persona;
- topbar: notification;
- vùng nội dung chính;
- Inspector bên phải: chi tiết agent, member hoặc task;
- modal: tạo việc mới, phê duyệt.

Không redesign.

## 2. Điều hướng sidebar

| # | Trang | Route | Nội dung | API |
| --- | --- | --- | --- | --- |
| 1 | Không gian làm việc | `/` | Việc mở của tôi (được giao + tôi yêu cầu), phê duyệt đang chờ, hội thoại gần đây. **Bỏ** widget analytics, sơ đồ kiến trúc | `GET /tasks`, `/notifications`, `/conversations` |
| 2 | Nhiệm vụ | `/tasks` | Một danh sách, lọc *giao cho tôi / tôi yêu cầu / tất cả được xem*; cột người nhận là **người hay agent** (`assignee_kind`). Chọn task → Inspector: chi tiết, evidence, và với human task: "Gửi kết quả" (assignee), "Hủy" (requester) | `GET /tasks`, `/tasks/{id}`, `/tasks/{id}/detail`, `POST /tasks/{id}/result`, `POST /tasks/{id}/cancel` |
| 3 | Thành viên (mới, thay Studio; từ 13/10/2026 gộp cả trang Tác tử `/agents` cũ, `/agents` chuyển hướng sang đây) | `/members` | Tab *Danh bạ* (người + agent, lọc kind/role; hồ sơ agent có tab con *Tổng quan* / *Cấu hình* / *Memory*: *Cấu hình* là config editor + **chọn skill** từ `skill_options`, tắt/bật, chỉ có khi API cho phép (`local`/`test`/`demo`, `agent.read`); "Tạo agent" ở đầu danh bạ khi có `agent.create`; badge "Đã tắt" theo `disabled`); tab *Sơ đồ* (sơ đồ tổ chức theo `reports_to`, dùng lại `HierarchyTree` với dữ liệu thật); tab *Template* (role, corpus, effect) | `GET /members`, `/members/{id}`, `/templates/current`, `GET /agents/{id}/configuration`, `POST /agents/{id}/configuration-revisions`, `/agents/creation-options` |

Bỏ khỏi FE: Studio, Công cụ & Nguồn tri thức, Cài đặt & Quyền truy cập (mock), route `/mock/delegation` cùng `MockDelegationView` và `data/mockDelegationScenario.ts`. Xóa các file mock chỉ còn các màn này dùng.

## 3. Thành phần khác

| Thành phần | Yêu cầu |
| --- | --- |
| Hội thoại `/conversations/:id` | Chat + `ActivityBlock`/`RunStepsPanel` (dữ liệu run thật); menu "/" dùng `skill_options` từ cấu hình agent; trả lời input wait (gồm cổng "có điều tra không?") ngay trong ô chat |
| Approval panel | Mở từ hội thoại, notification hoặc trang Nhiệm vụ. Hiển thị effect (`GET /approvals/{id}/effect`), **danh sách ứng viên người nhận**, đề xuất giao human task, và (phase H) phê duyệt do agent yêu cầu hoặc do rule Template |
| Inspector | *Hồ sơ*: profile thật từ `/members/{id}`, cấu hình chỉ khi có `agent.read`. *Công việc*: task thật giao cho member đó (sửa lỗi lọc theo ID mock). *Routine*: giữ |
| Modal tạo việc | Danh sách agent đích từ `GET /agents`, không hardcode |
| Notification | Hiển thị đúng các kind: `task.assigned`, `task.cancelled`, `routine.alert`, `request.failed`, phê duyệt đang chờ |
| Đăng nhập / persona | Người mẫu từ `configs/environments/local/people.yaml` (`user-sample-*`), gồm user không role. Bỏ nút Google giả |
| Lỗi đã biết | `useConversation` xóa state khi lỗi mạng; danh sách agent hardcode (`identities.ts`); Inspector dùng agent mock |

## 4. Nguyên tắc

- Không còn dữ liệu mock trong luồng chính; không còn ID GSM (`user-van-hanh`, `agent-headline`…) trong `apps/web/src`.
- Chữ hiển thị theo i18n hiện có (vi/en).
- Mọi quyết định quyền vẫn ở backend; FE chỉ ẩn/hiện theo phản hồi API (403/404), không tự suy quyền.

## 5. Flow E2E bắt buộc (Playwright)

1. **Chat → phê duyệt → task:** requester hỏi → activity/steps hiện delegation → approval panel có ứng viên → duyệt → người nhận thấy task + notification.
2. **Agent giao việc cho người** (`_sample_b`): agent giao cho kỹ thuật viên → kỹ thuật viên mở task → gửi kết quả → run tiếp tục tới effect.
3. **Cấu hình:** người giám sát thêm skill cho agent → dùng `/<skill>` trong chat → run dùng version mới.

E2E chạy với model giả lập (deterministic), không gọi OpenAI thật. Backend cho E2E chạy với `CAI_ENV=test`, DB riêng, seed hai Template mẫu.

## Acceptance criteria

1. Không còn route hoặc màn mock; grep `apps/web/src` không còn ID GSM.
2. Bốn trang §2 và các thành phần §3 dùng API thật; lỗi API hiển thị rõ.
3. Ba flow §5 pass trong `npm run test:e2e`.
4. `npm run build`, `npm test` pass; component mới có unit test (Vitest + RTL).
5. Backend không đổi hành vi, trừ các chỗ FE cần; nếu có, route-coverage và contract check vẫn xanh.

## Cập nhật 26/09/2026 — sơ đồ phân cấp agent (PR #55)

Project Lead giữ sơ đồ phân cấp agent của PR #55 ở trang Không gian làm việc, thay cho mục "bỏ sơ đồ kiến trúc" ở §2 dòng 1: sơ đồ chỉ vẽ dữ liệu thật, không còn sơ đồ mô phỏng. Agent lấy từ danh bạ (`GET /agents`, 403 thì `GET /members?kind=agent`); quan hệ giao việc từ cấu hình coordinator (`GET /agents/{id}/configuration`), 403 thì từ `agent.delegate_ids` của `/members` khi viewer có `agent.read`, không có thì hiện agent thành gốc riêng kèm ghi chú. Chọn agent mở hồ sơ agent ở Inspector (`RegistryAgentProfile`). Nội dung trang chủ của §2 (việc mở, phê duyệt đang chờ, hội thoại gần đây) giữ nguyên; widget analytics vẫn bỏ.

## Kết quả review

Chưa có.
