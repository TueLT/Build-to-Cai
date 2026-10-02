# SPEC 045 — Tạm dừng và đổi hướng việc agent đang làm (pause & redirect)

- Trạng thái: **Draft** — đã cài đặt theo spec này trên worktree, chờ Project Lead review.
- Issue/PR: chưa có.
- Owner và nhóm phối hợp: chưa phân công.
- Người/ngày phê duyệt: chưa có.
- Quyết định nền: [Spec 003](003-execution-state.md) §3 (resume cùng run), [Spec 029](029-parallel-workers-and-queue-status.md)/
  [Spec 030](030-optimization-backlog.md) B1 (một request active mỗi hội thoại, hủy request đang chờ người),
  [Spec 036](036-run-budgets.md) (thời gian cây chỉ tính lúc chạy), [Spec 038](038-langsmith-tracing.md) (tracing),
  [Spec 044](044-lease-fencing.md) (dừng ở ranh giới bước, để sau).

## Mục tiêu

Người dùng đang xem agent làm việc muốn **dừng lại và chỉnh hướng** mà không mất phần đã làm:

1. Khi request của chính người dùng đang chạy, nút gửi trong khung soạn thành nút **Tạm dừng**; phím **Esc** cũng tạm dừng.
2. Agent dừng ở **điểm an toàn kế tiếp** (không cắt giữa lời gọi model/tool, không ghi effect dở). Mọi run trong cây (run gốc
   và run con) đều dừng; phần đã làm (kết quả tool, kết quả con, kế hoạch) giữ trong checkpoint.
3. Đang tạm dừng: người dùng **nhập chỉ dẫn** → run tiếp tục (cùng run, cùng thread) với chỉ dẫn đó trong context;
   **Tiếp tục** → chạy tiếp như cũ; **Hủy** (đã có, Spec 030 B1) → hủy cả cây.

## Chuẩn ngành (đã tra cứu)

- Claude Code: Esc ngắt phản hồi/lời gọi tool hiện tại nhưng giữ phần đã làm để người dùng chỉnh hướng ngay
  ([how2shout](https://www.how2shout.com/?p=87499)).
- Bài học UX: "dừng" làm thành hủy lời gọi model (mất ngữ cảnh) trong khi người dùng muốn "đổi hướng, đừng làm lại"; giữ
  ngữ cảnh dở dang làm tần suất ngắt tăng ~10 lần
  ([tianpan.co](https://tianpan.co/blog/2026-06-02-the-interrupt-ui-that-taught-your-users-to-never-interrupt-the-agent)).
- LangGraph chỉ checkpoint ở ranh giới bước; hủy cứng giữa node làm mất việc đang dở và node chạy lại khi resume. Dừng có
  chủ đích dùng `interrupt()` rồi `Command(resume=…)` trên cùng thread
  ([interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts),
  [human-in-the-loop](https://docs.langchain.com/oss/python/langgraph/human-in-the-loop)).
- Lỗi cần tránh: giao diện báo đã ngắt nhưng agent vẫn chạy tiếp
  ([claude-code#3455](https://github.com/anthropics/claude-code/issues/3455)). Ở đây trạng thái "đã dừng" chỉ hiện khi cả cây
  đã ở điểm ổn định (không run nào `queued`/`running`, không dispatch dở); trước đó là "Đang dừng…".

## Ngoài phạm vi

- Hủy lời gọi model/tool **đang chạy** (abort request tới provider). Lượt đang chạy làm xong rồi mới dừng (xem câu hỏi mở).
- Tạm dừng request đang `queued` (dùng hủy request đã có) hoặc request đang chờ người (approval/input/access/việc giao cho
  người): không có gì đang chạy để dừng.
- Đính kèm file vào chỉ dẫn; tạm dừng từ Telegram.
- Tự hết hạn request tạm dừng lâu: **không làm** — Project Lead chốt 02/10/2026 (Q4): request tạm dừng không bao giờ hết
  hạn, nhưng phải hiện rõ (xem Web).
- Đổi graph (node/edge mới): không đổi, `GRAPH_VERSION` giữ 3.

## Thiết kế

### Trạng thái

| Thành phần | Thay đổi |
| --- | --- |
| `turn_requests.pause_requested_at` (migration 0037) | Đặt khi có yêu cầu tạm dừng; xóa khi tiếp tục. Cờ chung cho cả cây run của request. |
| `turn_requests.resume_message_id` (0037) | Message chỉ dẫn của lần tiếp tục gần nhất; NULL = "Tiếp tục" không chỉ dẫn. |
| `runs.wait_reason = paused` (0037 mở rộng check) | Run dừng ở điểm an toàn: `waiting_human`, `wait_id = <run>:paused:<n>`, `wait_revision = n`. |
| State graph `pause_revision` | Số lần run đã dừng (key mới, mặc định 0; checkpoint cũ đọc được). |
| `RequestView.pause_state` | `pausing` (cờ đặt, cây còn chạy), `paused` (cờ đặt, cây ở điểm ổn định), `null`. Chỉ cho request `active`. Không xét lease: lượt nhả lease ngay sau khi cây dừng không phát event, xét lease thì web có thể đứng mãi ở `pausing`. |
| `RequestView.paused_at`, `ConversationView.paused_at` (02/10/2026, chỉ đọc) | Lúc cây vào trạng thái dừng: `updated_at` mới nhất của run `waiting_human/paused` trong cây (không có run nào dừng thì lúc yêu cầu tạm dừng). Chỉ có khi `pause_state = paused`; ở hội thoại chỉ có khi đọc qua danh sách. Không migration. |

Request tạm dừng vẫn `active` và giữ slot của hội thoại (tin gửi sau xếp hàng như khi chờ người); lease đã nhả.

### Điểm an toàn

Đầu các node có lượt model (`act`, `synthesize`, `revise`, `repair`) và đầu node gọi tool (`run_tool`). Ở đó graph hỏi
`PausePort.pause_requested(run_id)` (đọc cờ của request gốc qua cây run); có cờ → `interrupt({"wait_reason": "paused"})`.
Node có interrupt không có side effect trước interrupt (quy ước sẵn có của graph). Không phải điểm dừng:

- lời gọi model/tool đang chạy (làm xong rồi dừng ở điểm kế tiếp);
- `apply_effect` (effect đã được người duyệt; dừng ở lượt model sau đó);
- lượt đánh giá/tổng hợp của moderator tranh luận (bên tranh luận là run con, dừng ở `act` của chúng);
- node chờ người/chờ con.

Giao việc: run cha chờ con (`waiting_children`, không làm gì); run con đang chạy dừng ở điểm an toàn của nó; run con được
dispatch khi cờ đang đặt vẫn được tạo rồi dừng trước lượt model đầu tiên.

### Tiếp tục và đổi hướng

1. API `resume` xóa cờ, ghi chỉ dẫn (nếu có) thành tin nhắn của requester trong hội thoại (`run_id` = run gốc, vào history
   lượt sau như reply) và `resume_message_id`.
2. Worker (`Worker.resume_paused_runs`): mỗi run `waiting_human/paused` mà request gốc `active` và **không còn cờ** → mở lượt
   dưới lease request (`_in_pass`), kiểm lại `agent.execute` của requester trên agent của run, rồi
   `Coordinator.resume_paused` (CAS `waiting_human/paused → running`, `Command(resume={pause_resume, actor_id, guidance})`).
3. Node đã dừng chạy lại từ đầu và gọi lại `interrupt()` để nhận giá trị resume. Lần chạy lại này phải đi đúng nhánh interrupt
   dù cờ đã xóa: Coordinator truyền `configurable.pause_resume = n` cho lượt resume (và cho `retry_from_checkpoint` khi
   checkpoint còn interrupt `paused`), node so với `pause_revision + 1` của state. Node sau đó có `pause_revision = n` nên
   không dừng lại vì giá trị này.
4. Chỉ dẫn vào `history` của run như một lượt của requester (tiền tố của platform: chỉ dẫn mới ưu tiên hơn hướng trước).
   Dừng ở `run_tool` mà có chỉ dẫn → bỏ lời gọi tool model đã chọn, lượt model kế tiếp quyết định lại theo chỉ dẫn; "Tiếp
   tục" không chỉ dẫn → gọi đúng tool đó.
5. Mọi run đang dừng trong cây nhận cùng chỉ dẫn (run con cũng nhận, vì việc của nó có thể phải đổi). Run cha đang chờ con
   không nhận trực tiếp; nó thấy kết quả con đã đổi hướng.
6. Đua: run đọc cờ ngay trước khi API xóa cờ vẫn có thể dừng sau đó; worker thấy run `paused` mà cờ đã xóa nên resume nó với
   chỉ dẫn của lần tiếp tục gần nhất (đúng lần tạm dừng nó đã đọc).

### API

| Route | Body | Quyền | Kết quả |
| --- | --- | --- | --- |
| `POST /api/v1/requests/{id}/pause` | `{expected_version}` + Idempotency-Key | `request.cancel` trên requester, bind (request, version) — như hủy request đang chờ | `RequestView` (`pause_state = pausing`). 409: không `active`, version khác, hoặc không có gì đang chạy (đang chờ người). Đã có cờ → 200, không đổi gì. |
| `POST /api/v1/requests/{id}/resume` | `{expected_version, text?}` + Idempotency-Key | Chỉ requester; `request.reply` trên requester, bind (request, version, text) — như trả lời agent | `RequestView`. 409: không có cờ tạm dừng, version khác. Cùng key + payload → trả lại kết quả cũ (không ghi trùng tin nhắn). |
| `POST /api/v1/requests/{id}/cancel-waiting` | (đã có) | (đã có) | Hủy được request đã dừng (cây ở điểm ổn định). Đang dừng dở (`pausing`) → 409 như request đang chạy. |

Cả hai route mới gọi `PlatformServices.authorize` (có audit), có dòng trong `tests/route_authorization.py`, ghi audit
`request.pause_requested` / `request.resumed` và event `request.status_changed`. `turn_requests.version` **không đổi**: worker
kết thúc request bằng version lúc claim, tăng version giữa lượt làm request kẹt `active`. Không thêm action quyền mới.
Enum `WaitReason` thêm `paused` (OpenAPI, event schema, types FE sinh lại).

### Ngân sách và tracing

- Thời gian cây (Spec 036) là hợp các khoảng `_advance`; lúc tạm dừng không có khoảng nào chạy nên không tính. Lượt model và
  token không đổi; lượt model dở lúc bấm dừng vẫn tính.
- Tracing (Spec 038): lần dừng là span `human.wait` với `wait_reason = paused`; lượt tiếp tục là segment `resume:paused`
  (chỉ dẫn, có/không).

### Web

- Request `active` của chính viewer, cây đang chạy (hoặc chưa có run), không `pause_state` → nút **Tạm dừng** (icon,
  `aria-label`, `title` nhắc Esc) thay nút gửi.
  Ô nhập có chữ thì vẫn có nút gửi bên cạnh (tin mới xếp hàng như Spec 029, không bỏ hành vi cũ).
- **Esc** tạm dừng khi focus nằm trong vùng hội thoại (hoặc không có focus) và không có dialog/menu nào đang mở (menu "+",
  menu "/", panel file, dialog `aria-modal`) — không lấy Esc của dialog.
- Sau khi bấm: "Đang dừng…" (nút khóa) tới khi `pause_state = paused`. Đã dừng: dòng trạng thái "Đã tạm dừng", placeholder
  "Nhập chỉ dẫn mới cho agent…", nút **Tiếp tục** và nút **Hủy yêu cầu đang chờ** đã có; gửi chữ = tiếp tục với chỉ dẫn.
  Agent đang hỏi (input/access) thì chữ vẫn là câu trả lời như Spec 030 B3.
- Không có gì chạy → giữ nút gửi như cũ.
- **Không hết hạn, hiện rõ (02/10/2026, Q4):** request đã dừng hiện "Đã tạm dừng từ <thời gian>" (en: "Paused since …") ở
  (a) Workspace — mục riêng trong "Cần xử lý" (mở hội thoại), task của hội thoại đó trong "Tất cả công việc"; (b) mục hội
  thoại trong sidebar (icon tạm dừng + nhãn); (c) dòng trạng thái của hội thoại. Thời gian: cùng ngày `giờ:phút`, khác ngày
  thêm `ngày/tháng`, khác năm thêm năm.

## Phạm vi file/module

`backend/migrations/versions/0037_pause_and_redirect.py`, `backend/persistence/{schema,request_waits,queue}.py`,
`backend/harness/runtime/ports.py`, `backend/harness/runtime/messages.py`, `backend/harness/coordination/{graphs,orchestrator,worker,runner}.py`,
`backend/observability/tracing.py`, `backend/task_services/platform.py`, `backend/api/{v1,mappers}.py`,
`backend/api/schemas/{enums,commands,views}.py`, `backend/tests/route_authorization.py`, test liên quan,
`contracts/`, `apps/web/src/{api,components/workspace,i18n}`, `docs/implementation/platform-core.md`.

## Acceptance criteria

1. Request đang chạy, gọi pause → run đang làm dừng ở điểm an toàn kế tiếp (không gọi thêm model/tool); cây có run con thì
   run con dừng, run cha giữ `waiting_children`; request `active`, lease NULL, `pause_state = paused`.
2. Tiếp tục kèm chỉ dẫn → cùng `run_id`, lượt model kế tiếp thấy chỉ dẫn trong history; dừng ở `run_tool` thì tool đã chọn
   không bị gọi; tin chỉ dẫn hiện trong hội thoại. "Tiếp tục" không chỉ dẫn → chạy tiếp đúng bước đang chờ.
3. Hủy request đã dừng → cả cây `cancelled`, slot giải phóng (Spec 030 B1).
4. Pause request `queued` hoặc đang chờ người → 409; người không có quyền → 403; resume khi không dừng → 409; resume của người
   không phải requester → 403.
5. Thời gian tạm dừng không tính vào `CAI_RUN_TREE_MAX_SECONDS`.
6. Web: nút Tạm dừng/Esc chỉ khi request của viewer đang chạy; Esc không kích hoạt khi dialog/menu mở; trạng thái Đang dừng →
   Đã tạm dừng; Tiếp tục/gửi chỉ dẫn gọi route resume.

## Verification

Unit: `tests/unit/test_pause_and_redirect.py` (graph + Coordinator in-memory: dừng trước tool/lượt model, chỉ dẫn vào history,
bỏ tool khi có chỉ dẫn, "Tiếp tục" gọi tool, run con dừng, chạy lại từ checkpoint giữ chỉ dẫn), route table.
Integration: `tests/integration/test_pause_and_redirect_flow.py` (PostgreSQL + runner thật + model scripted: pause/resume qua
HTTP, 409/403, hủy request đã dừng). Web: `ConversationView.test.tsx`, `useConversation.test.ts`. Mô tả cài đặt:
`docs/implementation/platform-core.md` §39.

Đã chạy (worktree, model scripted, PostgreSQL test riêng): test mới (8 unit, 2 integration) pass; `test:api` 1382 pass /
3 skip; `test:db` 526 pass, 8 lỗi có sẵn trên origin (`test_connectors.py`); `npm test` 243 pass, 2 lỗi có sẵn
(`ConnectionsView.test.tsx`, `SettingsView.test.tsx`); `npm run build`, `api.export_contracts --check` pass. Chưa chạy E2E, chưa thử model thật/trình
duyệt.

## Câu hỏi mở

1. Có hủy lời gọi model đang chạy khi bấm dừng (abort HTTP tới provider, mất token đã dùng) để dừng nhanh hơn không? Hiện
   chờ lượt đó xong (có thể vài chục giây).
2. Chỉ dẫn có nên tới cả run cha đang chờ con (chèn vào history của nó trước lượt tổng hợp) không? Hiện chỉ run đang dừng nhận.
3. Người có grant `request.cancel` (không phải requester) dừng được nhưng không tiếp tục được (chỉ hủy). Có cần cho họ
   "Tiếp tục" không chỉ dẫn?
4. ~~Request tạm dừng giữ slot hội thoại vô thời hạn (như chờ người). Có cần hạn tự hủy/nhắc không?~~ **Đã chốt
   02/10/2026 (Q4):** không hết hạn; hiện rõ "Đã tạm dừng từ …" ở Workspace, sidebar và dòng trạng thái (mục Web).
5. Khi đang chạy mà ô nhập có chữ, giữ nút gửi (xếp hàng) bên cạnh nút Tạm dừng. Có muốn Enter khi đang chạy = dừng rồi
   gửi chữ làm chỉ dẫn (kiểu Claude Code) thay vì xếp hàng không? **Để sau (02/10/2026, Q3):** chuyển sang
   [Spec 049](049-type-to-redirect.md) (Draft — todo); spec này giữ hành vi xếp hàng.
6. Điểm dừng chưa gồm `apply_effect` và lượt moderator tranh luận; cần thêm không?

## Kết quả review

Chưa review.
