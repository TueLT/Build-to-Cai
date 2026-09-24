# F03 — Tab "Nhiệm vụ / Công việc": tối ưu list, phân trang FE, evidence UI và task status

> **Legacy / tham khảo GSM v0.** Tài liệu này mô tả flow giai đoạn GSM v0 (trước Spec 009). Nội dung GSM (agent, policy, fixture trong `configs/`, headline, handoff HR, luật T10, đường cấu hình file-based) đã bị gỡ khỏi `main` ở Spec 009 Phase F và còn ở nhánh `legacy/full-scope`. Tên file, lệnh và ID nêu dưới đây có thể không còn tồn tại. Cơ chế hiện hành: [platform-core.md](platform-core.md).

Ngày: 21/09/2026 · Branch: `feat/f03-tasks-tab-backend` · Feature: F03 (roadmap.md §3.1) · Spec: 003, 004 · ADR liên quan: 004, 007

Bốn thay đổi cho backend + FE của tab task. Tất cả giữ nguyên contract hiện hành: không thêm
`POST /tasks`, không đổi `TaskView`/`TaskPage`/cursor, pagination default 50/max 100 theo ADR 007.

## 1. GET /api/v1/tasks: membership + cursor lọc trong SQL

**Trước:** `PlatformServices.list_tasks` đọc toàn bộ task của org, authorize từng row trong Python
(kèm một lần ghi audit cho mỗi row), rồi route cắt trang trong memory (`paginate_authorized`).
FE lại kéo mọi trang mỗi lần SSE bump → mỗi event là một lần đọc cả bảng + N lần thẩm định.

**Sau:** `list_tasks(verified_user_id, *, cursor, limit)` (`backend/task_services/platform.py`):

- SQL: `WHERE org_id = :org AND (requester_id = :user OR assignee_ref = :user)` + boundary
  `tuple_(created_at, task_id) < cursor` + `ORDER BY created_at DESC, task_id DESC`. Predicate
  membership đối chiếu 1:1 với membership gate của `_read_task` nên không thu hẹp/mở rộng quyền.
- Policy (`task.read` trên `task:<assignee_ref>`) và `source.read` cho từng nguồn trong
  `result_payload.handoff_payload` vẫn thẩm định từng row của trang (`_task_visible`). Row bị deny
  không xuất hiện trong kết quả lẫn trong giá trị cursor; trang sau bắt đầu sau key của row allowed
  cuối, không bỏ sót row.
- Cursor giữ nguyên `kind="tasks"` + key `{"created_at": iso, "task_id"}` — cursor cũ đang lưu hành
  vẫn hợp lệ. `InvalidLimit` → 422, `InvalidCursor` → 422 (errors.py) như cũ.
- Audit: vẫn ghi cho từng row được thẩm định nhưng chỉ trong trang (≤ limit + chunk) thay vì toàn org.

**Migration 0009** (`backend/migrations/versions/0009_tasks_list_indexes.py`): hai index phục vụ
OR-membership kèm sort — `ix_tasks_org_id_requester_id_created_at_task_id` và
`ix_tasks_org_id_assignee_ref_created_at_task_id`. `alembic check` sạch sau khi cập nhật
`backend/persistence/schema.py`.

`paginate_authorized` giữ nguyên cho requests/notifications (ngoài phạm vi task này).

## 2. FE: đọc một trang + "Tải thêm"

- `client.ts`: `listTasksPage({ cursor })` đọc một trang; bỏ `listTasks`. `listAllPages` vẫn còn
  cho conversations/messages/requests/notifications/routines.
- Hook mới `apps/web/src/api/useTaskList.ts`: trang đầu reload theo `[devUser, stream.revision]`
  (SSE invalidation) và polling khi stream `fallback` như cơ chế cũ; `loadMore()` nối trang kế theo
  `next_cursor`.
- `TasksView`: nút "Tải thêm task" khi `hasMore`.
- Hạn chế đã chấp nhận: badge số task (sidebar) đếm trên các trang đã load, không phải tổng org.

## 3. UI nội dung bàn giao đã duyệt (evidence) gắn vào Inspector

`TaskDetailPanel.tsx` export `TaskEvidenceSection({ taskId, devUser })` — phần nội dung payload đã
duyệt (title, summary, observations, hypotheses, limitations, requested_followup) và bằng chứng
nguồn qua `MessageSources`, đọc `GET /tasks/{task_id}/detail`. Inspector render section này khi
chọn task. Xử lý trạng thái:

- 409 (task không gắn effect handoff đã duyệt): "Task không có nội dung bàn giao đã duyệt."
- 403 (thiếu task.read/source.read — thiếu một quyền là deny toàn bộ detail): thông báo deny,
  không hiển thị phần dữ liệu nào.
- Lỗi khác: `ApiErrorBanner` giữ correlation_id như cũ.

## 4. Producer `task.status_changed`

**Trước:** không gì cập nhật `tasks.status` sau khi insert `open`; event có wire model + access rule
nhưng không có producer; các cột board `in_progress`/`waiting` luôn trống.

**Sau:** `backend/persistence/tasks.py` — `transition_task_for_run(conn, run_row)`, hook trong
`PgRunStore.update` (`backend/persistence/harness_stores.py`) cùng transaction với run update:

- Chạy khi run có `task_id` và là root (`parent_run_id` NULL) — P03.9: root workflow owner tổng hợp,
  child không tự complete task.
- Map run → task: `running→in_progress`, `waiting_children`/`waiting_human→waiting`,
  `succeeded→completed`, `failed→failed`, `cancelled→cancelled`.
- Bảng transition hợp lệ: `open→{in_progress, waiting, cancelled}`,
  `in_progress→{waiting, completed, failed, cancelled}`, `waiting→{in_progress, completed, failed,
  cancelled}`; terminal là điểm dừng. Transition sai/không đổi → no-op, không bao giờ làm fail việc
  lưu run.
- Phát `task.status_changed` qua outbox cùng transaction: payload `{"task_id", "version"}`
  (TaskPayload, Spec 004 §5), audience `user_ids: [requester_id, assignee_ref]`; stream vẫn
  re-authorize TASK_READ theo viewer hiện hành.

**Giới hạn phải nói rõ:** task HR do CreateHRHandoff tạo không có run nào trỏ tới nên giữ `open` —
đúng P01.4 và điểm dừng demo tuần 1. Hiện chưa có loại task nào khác trong dữ liệu thật, nên producer
được chứng minh bằng integration test; trigger tự nhiên sẽ có khi investigation task (P01.6) được
implement. Không tuyên bố flow nghiệp vụ nào đã "có tiến độ".

## 5. Task điều tra khi "Giao việc mới" (P01.2, P01.6) — cập nhật cùng ngày

**Trước:** lệnh mục 4 chỉ được chứng minh bằng test vì không có loại task nào có run trỏ tới. Task
duy nhất tồn tại là task HR sau approval; gửi "Giao việc mới" không bao giờ sinh task trên board.

**Sau:** `PgInvestigationTaskSink.ensure_for_run` (`backend/persistence/tasks.py`) — orchestrator
gọi qua port `InvestigationTaskSink` (Protocol trong `orchestrator.py`, inject ở `runner.py`) đúng
một điểm: sau khi delegation được admit, trước khi run ghi `waiting_children` (P01.6: task điều tra
chỉ tạo khi agent top-level trả outcome `delegate`; chat thường và run bị deny vẫn là run không
task — P01.1). Một transaction: khoá run row → chỉ root run chưa có task mới tạo → task `open`
(requester = người giao, assignee = agent nhận việc, objective = text lệnh) → gắn `runs.task_id` →
outbox `task.created` (aggregate_version 0, audience người giao). Idempotent theo run: gọi lại trả
task đã có; child/nested run không tạo task (P01.3 — delegation không sinh task riêng, các child
run cùng thuộc task điều tra).

Từ đó producer mục 4 có trigger tự nhiên: task đi `waiting` (waiting_children) → `in_progress`
→ `completed`/`failed` theo root run, kèm `task.status_changed` nên bảng/Kanban tự cập nhật qua SSE.

- Config demo (T04, `configs/policies/org-cai-demo.json`): thêm grant `task.read` trên
  `task:agent-coordinator` và `task:agent-headline` cho `user-van-hanh` — thiếu grant này thì
  requester không thấy task điều tra của chính mình (cả list lẫn SSE đều thẩm định
  `task:<assignee_ref>`). FilePolicyRepository reload theo fingerprint nên không cần restart vì grant.
- `handoff.py`: task HR lấy `source_task_id` từ `runs.task_id` khi graph state không có (P01.4
  "liên kết task điều tra"; task điều tra sinh sau khi run start nên state không mang được ID).
  Lưu ý bảng `effects` không có cột `source_task_id` — không đưa vào insert effects.
- FE: "Giao việc mới" (Tasks tab) và composer workspace luôn mở **chat mới**:
  `sendMessage(text, { newConversation: true })` tạo conversation mới thay vì tái dụng hội thoại
  đang mở, đồng thời dọn history/requests/runs của hội thoại cũ để view không trộn state.

## Kiểm chứng

- Backend unit: 363 passed, 3 skipped (`npm run test:api`).
- Backend integration (PostgreSQL compose local, `npm run test:db`): toàn bộ pass, gồm test mới
  `test_task_list_pagination.py` (cursor walk, deny không vào cursor, 422), 
  `test_task_status_transitions.py` (lifecycle, child no-op, terminal no-op, task HR giữ open) và
  case `task.status_changed` trong `test_stream.py` (viewer có grant nhận, không grant bị skip).
- FE: `npm test`, `npm run typecheck`, `npm run build` pass. Test mới: `useTaskList.test.tsx`
  (trang đầu + load more + reset khi revision đổi + lỗi), `TaskDetailPanel.test.tsx` viết lại cho
  section (200/403/409/thu hồi quyền).
- Lưu ý: 2 test trong `App.test.tsx` ("báo không đủ quyền 403", "báo phụ thuộc chưa sẵn sàng 503")
  fail sẵn trên branch gốc trước thay đổi này (đã xác nhận bằng stash) — không thuộc phạm vi task.
- Phần mục 5 (cập nhật muộn 21/09): test đã viết — `test_investigation_task.py` (delegate tạo đúng
  một task đi hết lifecycle, chat thường không tạo task, mất grant thì ẩn khỏi board),
  `useConversation.test.tsx` (newConversation luôn mở chat mới), `App.test.tsx` (modal → chat mới).
  **Chưa chạy test/typecheck/build cho phần này** theo yêu cầu review thủ công trực tiếp; kết quả
  kiểm chứng sẽ cập nhật sau khi chạy lại bộ lệnh chuẩn.

## Chưa làm / cần quyết định riêng

- UI phân trang đầy đủ (số trang, jump) — hiện mới "tải thêm".
- Requests/notifications lists vẫn phân trang sau lọc quyền (cùng pattern cũ).
- Grammar/rule chi tiết P01.6 còn mở; sink hiện bám đúng hướng đã duyệt "delegate → task, chat → không".
- Sửa 2 test FE pre-existing nêu trên.
- Chạy lại bộ kiểm chứng chuẩn cho phần mục 5 (hiện đang nợ theo ghi nhận ở trên).
