# SPEC 166 — Hoạt động của agent: đang làm, đã lên lịch, đã xong

- Trạng thái: **Approved** 22/10/2026, quyết định dưới sự chấp thuận chung của owner ngày 21/10/2026 cho vòng 1 của kế
  hoạch production (`/mnt/project-files/plans/streams/README.md`, quy tắc 1: Q&A của rule 6 được miễn; mọi quyết định ghi ở
  mục [Quyết định](#quyết-định)).
- Issue/PR: PR của thread "Platform features backlog" (bước 7 của kế hoạch).
- Owner và nhóm phối hợp: BE + FE
- Người/ngày phê duyệt: owner (Project Lead), chấp thuận chung 21/10/2026
- Bảng north-star (`/mnt/project-files/research/north-star/north-star-map.md`): AC-1 (xem hoạt động: đang làm, đã lên lịch,
  đã xong, theo từng agent, dừng và mở được). Giữ RT-9 (dừng việc và hủy lịch là hai thao tác riêng).
- Nền: [Spec 003](003-execution-state.md) (turn request), [Spec 045](045-pause-and-redirect.md) (tạm dừng),
  [Spec 055](055-rooms-and-agent-dialogue.md) (dừng một run), [Spec 062](062-plan-step-cards-parallel-tasks.md) (việc `#n` trong hội
  thoại), [Spec 063](063-tools-skills-naming-and-capabilities.md) §3 và [Spec 165](165-routines-v2.md) (routine).

Đường dẫn code tính từ gốc repo, đối chiếu trên `main` tại `bc723e4`.

## Hiện trạng (trước spec này)

- Việc của agent là **turn request** (`turn_requests`: `queued` | `active` | `finished` | `cancelled` | `failed`) với cây run
  (`runs`). Người dùng chỉ thấy việc đang làm **trong từng hội thoại** (dải việc `#n`, nút Dừng, Tạm dừng) và chấm trạng thái
  trên sơ đồ agent (`GET /agent-activity`: số run đang làm/chờ theo agent, không có danh sách).
- Trang **Công việc** (`/tasks`) liệt kê *task* (việc giao bằng effect hoặc form giao việc), không phải lượt agent làm trong
  hội thoại; tab "Công việc" trong hồ sơ agent lọc các task đó theo agent.
- Lịch chạy chỉ thấy ở tab Routine của hồ sơ agent (danh sách routine của mình, mọi agent).
- Admin có trang request của cả org (G13, `GET /admin/requests`), không dành cho người dùng thường.
- Không chỗ nào trả lời "agent của tôi đang làm gì, sắp làm gì, vừa làm xong gì" trên một màn.

## Cách ngành làm

| Hệ thống | Màn | Nhóm | Dừng / hủy | Theo agent |
|---|---|---|---|---|
| dots ([Controls](https://learn.chatgpt.com/docs/dots/controls#stop-work), [Getting started](https://help.openai.com/en/articles/20001530-getting-started-with-your-dot)) | hồ sơ dot → **Activity**; **Recent activity** trong hồ sơ; mục **Scheduled** | In progress, Scheduled, Completed | "Open a delegated task in Activity to inspect and stop that task"; "Open Scheduled to disable or delete the recurring task" | một dot mỗi người (Activity nằm trong hồ sơ) |
| ChatGPT Tasks ([Tasks in ChatGPT](https://help.openai.com/en/articles/10291617-tasks-in-chatgpt)) | trang **Scheduled** | active, paused, completed | tạm dừng, sửa, xóa; xóa task không xóa chat | — |
| Grok Bot (bảng north-star, b3) | danh sách routine của từng Bot; sidebar có **Needs attention** / **Unread activity** | — | xóa routine ngay, không hoàn tác | theo Bot |
| Claude Code background agents ([issue 30528](https://claudeissues.com/issue/30528-improve-background-agent-visibility-sort-active-agents-to-top-and-show-current-a)) | danh sách agent nền | running/pending tách khỏi completed (sửa từ danh sách phẳng theo thời điểm) | dừng agent đang chạy | — |

Bài học: ba nhóm cố định (đang làm, đã lên lịch, đã xong), việc đang chạy luôn ở trên; mỗi dòng mở được tới nơi làm việc;
**dừng việc** và **hủy lịch** là hai nút khác nhau; danh sách sống trong hồ sơ agent (theo agent) và có một màn tổng.

## Mục tiêu

1. Một màn **Hoạt động** cho mọi agent của người dùng, lọc được theo agent; cùng nội dung trong tab **Hoạt động** của hồ sơ
   agent (đã lọc sẵn agent đó).
2. Ba nhóm: **Đang làm** (xếp hàng, đang chạy, chờ bạn, tạm dừng), **Đã lên lịch** (routine đang bật, theo lần chạy tới),
   **Đã xong** (xong, lỗi, đã hủy; 7 ngày gần nhất, tải thêm).
3. Mỗi dòng: **Mở** (tới hội thoại của việc / của routine); việc đang làm có **Dừng** (xác nhận một bước); lịch có **Tạm
   dừng lịch** (không đụng việc đang chạy).
4. Cập nhật sống theo luồng sự kiện như sơ đồ agent; không polling dày.

Ngoài phạm vi: việc của người khác (admin xem ở G13), việc con trong cây run (mở hội thoại để xem), sửa lịch tại màn này
(mở tab Routine), hộp "Cần bạn xử lý" (bước 8, AC-4).

## Thiết kế

```mermaid
flowchart LR
  subgraph Web
    P["/activity (mọi agent, ?agent=)"]
    T["Hồ sơ agent: tab Hoạt động"]
    A[ActivityPanel]
  end
  P --> A
  T --> A
  A -- "GET /api/v1/activity?agent_id=&cursor=" --> R[activity route]
  R --> S[ActivityServices]
  S -- "request.read (S2, chính mình)" --> Q[(turn_requests + runs + conversations + messages)]
  S -- "routine.read (S2)" --> RT[(routines)]
  A -- "Dừng" --> X1["POST /requests/{id}/cancel | /cancel-waiting | /runs/{root}/stop"]
  A -- "Tạm dừng lịch" --> X2["PATCH /routines/{id} enabled=false"]
  A -- "Mở" --> C["/conversations/{id}"]
```

### §1 API

`GET /api/v1/activity` (tag `agents`), tham số `agent_id` (tùy chọn), `cursor` (trang kế của **Đã xong**), `limit`
(như mọi danh sách: mặc định 50, tối đa 100, chỉ áp cho Đã xong; cursor hỏng → 422 `invalid_cursor`). Quyền: owner rule S2 `request.read` và `routine.read` trên chính viewer (như
`/agent-activity`); chỉ việc **do viewer gửi** (`turn_requests.requester_id`) và routine **viewer tạo**.

`ActivityView`:

- `in_progress: ActivityWorkItem[]` — request `queued`/`active`, mới nhất trước, tối đa 50.
- `scheduled: RoutineView[]` — routine `enabled` có `next_scheduled_at`, gần nhất trước (≤ 50 mỗi người theo Spec 165);
  cùng dạng với `GET /routines` nên web nói lịch bằng lời bằng `describeSchedule` sẵn có.
- `completed: ActivityWorkItem[]` + `next_cursor` — request `finished`/`failed`/`cancelled` tạo trong 7 ngày, mới nhất
  trước (theo `created_seq`), phân trang cursor.

`ActivityWorkItem`: `request_id`, `version`, `conversation_id`, `conversation_title` (null = chưa đặt tên), `agent_id`,
`task_number`, `text` (180 ký tự đầu của tin mở việc), `state`, `run_id` (run gốc), `created_at`, `started_at`
(`claimed_at`), `finished_at` (`updated_at` của request đã kết thúc), `stop` (cách dừng, null = không dừng được), `routine_id`
(việc do routine mở).

`state`: `queued` | `working` | `waiting_you` (run gốc `waiting_human` chờ duyệt/trả lời) | `paused` (Spec 045) |
`finished` | `failed` | `cancelled`. `stop`: `cancel` (đang xếp hàng) | `stop_run` (đang chạy: dừng run gốc = hủy request,
Spec 055) | `cancel_waiting` (chờ bạn hoặc tạm dừng, Spec 030 B1). Web gọi đúng route sẵn có theo `stop`, không có route
dừng mới.

### §2 Web

- Route `/activity`, mục điều hướng **Hoạt động** (sau Công việc). Bộ lọc agent (`?agent=` trên URL, mặc định Tất cả).
- `ActivityPanel` (dùng chung): ba vùng có tiêu đề và số đếm; trống thì một dòng chữ; dòng = tiêu đề hội thoại hoặc đoạn đầu
  của việc, nhãn trạng thái, tên agent (màn tổng), `việc #n`, "từ lịch chạy", thời điểm tương đối kèm giờ đầy đủ ("bắt đầu
  5 phút trước", "xong …", "Lần chạy tới: …"); nút **Mở**, **Dừng** (xác nhận một bước "Dừng việc này của {agent}? Phần đã làm
  vẫn ở hội thoại."), **Tạm dừng lịch**, và **Sửa lịch** trong hồ sơ agent (sang tab Routine). Đã xong tải 20 dòng, **Xem
  thêm** tải thêm 20 tới 100 dòng; quá đó là dòng "Việc cũ hơn xem trong từng hội thoại".
- Hồ sơ agent: tab "Công việc" đổi thành **Hoạt động** (`ActivityPanel` lọc agent) và giữ danh sách task giao cho agent ở
  cuối tab dưới tiêu đề "Việc được giao".
- Đọc lại khi luồng sự kiện báo hoạt động (như `useAgentActivity`) và khi tab trình duyệt hiện lại; vi + en; phone
  một cột.

### §3 Dữ liệu

Không bảng mới. Migration `0091_activity_indexes`: index `(org_id, requester_id, created_seq)` trên `turn_requests` cho danh
sách theo người (đang làm và đã xong), và index một phần `(org_id, request_id) WHERE request_id IS NOT NULL` trên
`routine_occurrences` để biết việc nào do routine mở. Hai bảng đã có RLS (0079).

## Quyết định

1. Màn tổng `/activity` **và** tab trong hồ sơ agent, cùng một component (dots: Activity trong hồ sơ; nhiều agent nên cần
   màn tổng có lọc).
2. Chỉ việc của chính người xem; admin dùng G13.
3. Đơn vị "việc" là turn request (việc `#n` của hội thoại), không phải task hay run con.
4. Đã xong giữ 7 ngày trên màn này (lịch sử đầy đủ vẫn ở hội thoại); sắp theo lúc tạo, phân trang cursor.
5. Dừng dùng route sẵn có theo trạng thái; hủy lịch là "Tạm dừng lịch" (bật lại ở tab Routine), không xóa.
6. Tab "Công việc" của hồ sơ agent thành "Hoạt động"; task giao cho agent vẫn ở cuối tab.

## Kiểm thử

- DB + HTTP (`backend/tests/integration/test_activity.py`): việc xếp hàng có `stop: cancel`, đoạn đầu cắt 180 ký tự; lọc agent
  và người khác không thấy; hủy xong sang Đã xong, mới nhất trước, `limit=1` + cursor ra trang kế, cursor hỏng 422; run gốc
  chờ người → `waiting_you` / `cancel_waiting`; đang giữ lease → `working` / `stop_run`; routine bật có trong Đã lên lịch,
  routine tắt và routine của Template thì không, người khác không thấy; lần chạy của routine là việc có `routine_id`.
  Route có trong `route_authorization` (OWN_ITEMS) và danh sách route v1.
- Web (`apps/web/src/components/workspace/ActivityPanel.test.tsx`): ba phần, nhãn trạng thái, Dừng hỏi lại rồi gọi đúng route
  theo `stop`, Không thì không dừng, Mở, Tạm dừng lịch gửi `expected_version`, Xem thêm tăng `limit`, trống từng phần.
- Trình duyệt (`tests/e2e/activity.spec.ts`, `@goal:H2 @ns:AC-1`): việc xong và việc chờ bạn qua model scripted
  (`tests/e2e/model-scripts/activity.json`), routine bật qua API; mục Hoạt động trên thanh bên → ba phần → Dừng việc chờ (sang
  Đã hủy) → Tạm dừng lịch (rời Đã lên lịch, routine còn và tắt) → lọc agent khác qua `?agent=` → Mở tới hội thoại → tab
  Hoạt động của hồ sơ agent; ảnh desktop và phone 390 px không tràn ngang.
