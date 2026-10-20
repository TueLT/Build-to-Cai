# SPEC 096 — "Cần bạn xử lý" là danh sách việc còn mở, chuông là lịch sử

- Trạng thái: **Approved** 20/10/2026. Owner duyệt hướng đề xuất ("yes to all") và yêu cầu triển khai, merge, deploy.
- Issue/PR: [PR #235](https://github.com/HoangPhong210703/vsf-cAI-prj/pull/235)
- Owner và nhóm phối hợp: BE (notification), FE (trang chủ, chuông)
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead, 20/10/2026 (trong thread)
- Quyết định nền: [Spec 059](059-batch-authorization-read-paths.md) (đọc inbox một lô kiểm quyền),
  [Spec 065](065-tickets-and-admin-assistant.md) §9 (thông báo ticket), plan UI/UX 14/10 T5 (thông báo duyệt tự đánh dấu
  đọc khi đã quyết định).
- Nghiên cứu: `/mnt/project-files/specs/drafts/ux-r228-spec-notes.md` §8 (Jira, Slack, GitHub, Linear, Asana, Apple HIG).
- Liên quan: [Spec 097](097-plain-text-previews.md) (chữ xem trước của các mục).

## Bối cảnh

UX test trên prod sau PR #228 (finding 8): "Cần bạn xử lý" và chuông của Trưởng xưởng chồng mục trùng và mục đã cũ.

- Widget gộp ba nguồn: hội thoại đang chờ người xem (tính trực tiếp), task mở, và **mọi** thông báo chưa đọc từ trước tới
  nay (`PlatformWidgets.tsx`). Chỉ khử trùng `access.requested` với hội thoại đang chờ. `task.assigned` lặp với "Chờ bạn
  nhận"; wait quyền đã xong thì thông báo của nó quay lại thành "Cần duyệt".
- Bảng `notifications` không có trạng thái hay hạn. Chỉ thông báo duyệt tự đánh dấu đọc khi đã quyết định; hết hạn duyệt,
  task xong/hủy, câu hỏi đã trả lời, run dừng đều để thông báo nằm nguyên.
- Chuông đếm ở trình duyệt trên toàn bộ danh sách, không có giờ, "Đọc tất cả" gửi một request mỗi mục.

Sản phẩm khác: số trên chuông chỉ đếm việc gửi đích danh hoặc cần làm (Jira, Slack); GitHub, Linear, Asana không tự dọn mục
khi việc đã xong và người dùng phàn nàn chính điều đó.

## Mục tiêu

1. "Cần bạn xử lý" chỉ có việc còn mở của người xem, mỗi việc một dòng, tự biến mất khi đã xử lý, hết hạn hoặc bị hủy.
2. Thông báo có việc đi kèm tự đánh dấu đã đọc khi việc đó đóng.
3. Chuông là lịch sử: có giờ, số chưa đọc lấy từ server, "Đọc tất cả" là một request.

## Ngoài phạm vi

- Không thêm cột/bảng mới, không hết hạn hay xóa thông báo cũ, không gom thông báo theo luồng.
- Thông báo Spec 058 (`template_change.*`, đang chờ xóa) coi là thông tin.

## 1. Loại thông báo

- **Có việc đi kèm** (tự đóng khi việc đóng):
  - `approval.requested` (target = proposal): đóng khi proposal không còn revision `pending` chưa hết hạn, hoặc run của nó
    không còn `waiting_human`.
  - `task.assigned` (target = task): đóng khi task `completed` / `failed` / `cancelled`.
  - `access.requested` (target = hội thoại): đóng khi hội thoại không còn run nào của người nhận chờ `access`.
  - `room.question` (target = hội thoại): đóng khi hội thoại không còn run nào chờ `input` hỏi đích danh người nhận.
  - `ticket.created` gửi người xử lý (target = `T-n`): đóng khi ticket `resolved` / `rejected`.
- **Thông tin**: mọi loại khác (`agent.message`, `task.result`, `task.cancelled`, `request.failed`, `routine.failed`,
  `ticket.updated`, `room.mention`, `template_change.*`, …).

## 2. Backend

- Hàm `close_resolved_notifications(conn, org_id, recipient_id)`: một câu `UPDATE … SET read_at = now()` cho mỗi loại có
  việc đi kèm ở §1, chỉ trên thông báo chưa đọc của người nhận đó. Gọi ở đầu `list_notifications` và route đếm (dọn lúc
  đọc: luôn đúng, không cần móc vào từng chỗ đổi trạng thái). Giữ đoạn đánh dấu đọc khi duyệt hiện có.
- `NotificationView` thêm `created_at`.
- Route mới (mỗi route có dòng trong `backend/tests/route_authorization.py`, kiểm quyền qua `PlatformServices.authorize`
  như route thông báo hiện có):
  - `GET /api/v1/notifications/unread-count` → `{"unread": n}` (sau khi dọn; bỏ thông báo task người xem không đọc được
    như danh sách).
  - `POST /api/v1/notifications/read-all` → đánh dấu đọc mọi thông báo chưa đọc của người xem, trả số đã đánh dấu.
- `GET /api/v1/notifications` nhận `unread=true` để chỉ trả thông báo chưa đọc.

## 3. Web

- "Cần bạn xử lý" (`ActionWidget`): hội thoại đang chờ người xem + task mở/chờ của người xem + thông báo chưa đọc loại
  `approval.requested` và `ticket.created` (việc không có nguồn trực tiếp khác). Bỏ `task.assigned`, `access.requested`,
  `room.question` (đã có dòng hội thoại/task) và mọi thông báo thông tin. Khử trùng theo đích (task, hội thoại, proposal,
  ticket). Danh sách lấy thông báo bằng `unread=true`.
- Chuông: số chưa đọc từ `unread-count` (tải lại khi có event thông báo hoặc mở chuông); mỗi mục có giờ tương đối; "Đọc
  tất cả" gọi `read-all` một lần. Danh sách vẫn gồm cả mục đã đọc.
- Bản `WorkspaceView` cũ dùng cùng luật lọc nếu còn hiện.

## Phạm vi file/module

`backend/task_services/platform.py` (danh sách, đếm, đọc hết), module mới cho luật dọn (ví dụ
`backend/persistence/notification_lifecycle.py`), `backend/api/v1.py`, `backend/api/schemas/views.py`, `mappers.py`,
`backend/tests/route_authorization.py`, `contracts/openapi.json`, `apps/web/src/api/schema.d.ts` (sinh lại),
`apps/web/src/api/client.ts`, `apps/web/src/App.tsx`, `apps/web/src/components/workspace/intelligent/PlatformWidgets.tsx`,
`IntelligentWorkspaceView.tsx`, `apps/web/src/components/workspace/NotificationBell.tsx`, `WorkspaceView.tsx`,
`apps/web/src/i18n/locales/vi.ts`, `en.ts`, test tương ứng.

## Dependency và contract

- Route mới và field mới như §2. Không migration.
- Quyền: đọc/đếm như `notification.read` trên chính người xem; đọc hết như `notification.mark_read`.

## Acceptance criteria

1. Proposal hết hạn: thông báo `approval.requested` của nó đọc rồi sau lần đọc danh sách kế tiếp; không còn trong "Cần
   bạn xử lý".
2. Task xong hoặc bị hủy: `task.assigned` đọc rồi; task không còn hai dòng trong widget trước khi xong.
3. Wait quyền đã trả lời: `access.requested` không quay lại thành "Cần duyệt".
4. Ticket đã giải quyết: `ticket.created` của người xử lý đọc rồi.
5. `unread-count` khớp số mục chưa đọc của danh sách; `read-all` đánh dấu hết trong một request.
6. Mục chuông có giờ.
7. Route mới có trong `route_authorization.py`; người khác không đọc/đếm được inbox của người xem.

## Verification

- Integration: test mới cho từng luật dọn, đếm, đọc hết, quyền; Vitest cho `ActionWidget` và `NotificationBell`.
- Browser pass (Playwright): persona Trưởng xưởng với task đã xong, approval hết hạn; widget và chuông như trên.

## Kết quả review

Triển khai 20/10/2026 (nhánh `claude/project-thread-ylev8k`). Khác/chi tiết so với bản duyệt:

- Luật dọn ở `backend/persistence/notification_lifecycle.py`. `approval.requested` đóng khi proposal không còn revision
  `pending` chưa hết hạn, hoặc run của nó **đã kết thúc** (`succeeded`/`failed`/`cancelled`) thay vì "không còn
  `waiting_human`": orchestrator ghi proposal (kèm thông báo) trước khi chuyển run sang `waiting_human`, nên đọc danh sách
  giữa hai bước sẽ đóng nhầm thông báo vừa tạo. Run chờ việc khác mà proposal còn hạn thì thông báo còn mở tới khi hết hạn.
- "Cần bạn xử lý" vẫn nhận `room.question` và `access.requested` chưa đọc, khử trùng theo hội thoại với dòng "Chờ bạn trả
  lời": danh sách hội thoại chỉ gồm hội thoại riêng người xem tạo, nên câu hỏi/chờ quyền trong phòng không có dòng nào khác.
  Server đã tự đóng hai loại này khi wait được trả lời nên không còn mục cũ. Ticket mới có nhóm riêng "Ticket cần xử lý";
  nhóm "Lỗi"/"Thông báo" bỏ vì thông báo thông tin không vào widget.
- Chuông chỉ đọc lại lịch sử khi bảng đang mở; số chưa đọc đọc lại theo mọi event của stream và khi mở/đóng bảng.
- "Đọc tất cả" đánh dấu đúng các mục chưa đọc người xem thấy trong danh sách (thông báo task không đọc được vẫn ẩn, giữ
  nguyên), digest bind tập ID.
- `WorkspaceView` cũ không còn hiện ở app nên không đổi.
