# SPEC 085 — Agent nhận lại kết quả việc đã giao qua effect

- Trạng thái: **Đã triển khai, merge vào main qua PR #208 (16/10/2026).** Câu hỏi mở đã chốt với owner ngày 16/10/2026 (mục
  "Quyết định").
- Issue/PR: issue #119 (A01 không làm gì sau khi trưởng xưởng báo xong việc được giao).
- Owner và nhóm phối hợp: BE (persistence, queue, worker, Template), FE (chat).
- Người/ngày phê duyệt: owner, 16/10/2026 (chọn hướng "platform mở lượt mới", chốt 4 câu hỏi, rồi yêu cầu triển khai).
- Quyết định nền: [Spec 009](009-platform-core.md) §3 và §5 (assignment, effect `kind: task`),
  [Spec 054](054-approval-modes-and-live-progress.md) và [ADR 014](../decisions/014-approval-classifier-auto-mode.md) (chế
  độ duyệt, bộ duyệt tự động, `always_ask_human`), [Spec 055](055-rooms-and-agent-dialogue.md) §4 (hàng đợi theo
  requester), [Spec 062](062-plan-step-cards-parallel-tasks.md) §4–§6 (việc song song, số việc `#n`, thẻ việc ghim).
- Liên quan: PR #155 (A01 luôn đề xuất `task_assign` khi mã xe có thật), commit `fb21232f` (chỉ dẫn "đóng vòng" của A01).
  Khác với `turn_requests.follow_up_assignment_id` (migration 0052: người dùng hỏi tiếp việc đã xong của agent con).

## Bối cảnh

Effect `kind: task` (vd `task_assign` của `green_sm_fleet`) sau khi được duyệt tạo một task độc lập cho người nhận
(`backend/persistence/effect.py:164`, `_apply_task`: `source_run_id` = run đề xuất, `result_payload.effect_payload` = nội
dung đã duyệt), rồi run của agent kết thúc. Khi người nhận gửi kết quả, `record_result` chỉ ghi lên task
(`backend/persistence/human_tasks.py:188`: "không run nào chờ kết quả"). Worker chỉ resume kết quả của human task có
assignment (`resume_human_results`, `backend/harness/coordination/worker.py:910`). Hệ quả:

- Chỉ dẫn "Theo dõi việc đã giao cho xưởng (đóng vòng)" của A01 (`templates/green_sm_fleet/agents/gsm-quan-ly-doi-xe.yaml`)
  không bao giờ chạy: A01 không bao giờ nhận `human_result` của việc giao qua `task_assign`.
- Kiểm chứng 16/10/2026: test DB (luồng `_sample_b`) cho người nhận của task do effect tạo báo `done`, rồi chạy mọi vòng
  resume của worker: worker không xử lý gì, agent không có lượt model mới, run vẫn `succeeded`.
- Dòng "Trưởng xưởng kỹ thuật đã xong" trong ảnh của issue là dòng trạng thái việc của UI, không phải lời của A01.

Hôm nay platform không tự mở lượt nào cho agent, trừ routine. Chỉ có hai đường vào hàng đợi: `TurnQueue.enqueue` (tin của
người dùng, tác giả = requester) và routine (`backend/task_services/routines.py:226`, tác giả = requester = người tạo
routine). Trigger của Template chỉ có `kind: routine` (`backend/template/model.py:555`).

## Chuẩn ngành

Có hai cách đưa kết quả việc của người trở lại agent:

1. **Chờ bền trong cùng lượt chạy (durable wait).** Run dừng ở điểm chờ, lưu trạng thái, rồi được đánh thức bằng tín hiệu
   mang kết quả. Ví dụ:
   - LangGraph `interrupt()` chờ tới khi resume bằng `Command`
     ([interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)).
   - Temporal signal ([approval pattern](https://docs.temporal.io/design-patterns/approval)).
   - Copilot Studio "Request for information"
     ([Microsoft](https://www.microsoft.com/en-us/microsoft-copilot/blog/copilot-studio/introducing-request-for-information-in-copilot-studio-agent-flows/)).

   cAI đã làm cách này cho human task giao qua `delegate`. Cái giá: request giữ một slot active của requester tới khi người
   nhận xong.
2. **Sự kiện mở lượt chạy mới (event-triggered).** Việc xong là một sự kiện; platform mở lượt mới cho agent, kèm dữ liệu
   của sự kiện. Ví dụ:
   - Salesforce Agentforce "triggered agents" thức dậy theo sự kiện nghiệp vụ và chạy dưới một user có quyền hẹp
     ([giải thích, nguồn thứ ba](https://salesforcedictionary.com/blogs/agentforce-triggered-agents-explained-2026)).
   - OpenAI webhook `response.completed` báo việc nền xong để ứng dụng mở lượt mới
     ([webhooks](https://developers.openai.com/api/docs/guides/webhooks)).

Spec này theo cách 2. Cả hai nguồn cho cùng bài học: kết quả của người là dữ liệu, không phải chỉ dẫn; lượt chạy dưới quyền
hẹp; có dấu vết; và mỗi sự kiện chỉ đánh thức một lần.

## Quyết định (owner, 16/10/2026)

1. **Effect nào đánh thức agent:** chỉ effect `kind: task` mà Template bật trường `wake_agent_on_result: true`. Effect không
   bật giữ hành vi hôm nay. Lý do không bật cho mọi effect: mỗi lần đánh thức tốn lượt model (với GSM khoảng 3 run: A01, A02,
   A04), và có việc chỉ cần ghi nhận là xong.
2. **Kết quả nào đánh thức:** chỉ kết quả do người nhận gửi (`reason = submitted`), cả `done` lẫn `cannot_do`. Requester tự
   hủy việc (`cancelled_by_requester`) thì không đánh thức.
3. **Lượt mới có số việc `#n` và thẻ việc ghim** như việc do người gửi. Requester thấy agent đang kiểm và dừng được.
4. **Chế độ duyệt của lượt mới:** theo cài đặt hiện hành của requester (`effective_approval_mode`), như tin requester gửi
   lúc đó.

Đặt tên trường là `wake_agent_on_result` thay cho `follow_up` (tên ví dụ lúc Q&A), để không lẫn với "hỏi tiếp"
(`follow_up_assignment_id`) đã có.

## Mục tiêu

- Người nhận gửi kết quả cho task do effect bật `wake_agent_on_result` tạo → platform mở **đúng một** lượt mới trong hội
  thoại gốc, cho agent của request gốc, để agent làm tiếp. Với A01: giao A02 kiểm xe, giao A04 số xe cần, rồi báo trước và
  sau cho requester.
- Không đổi đường human task qua `delegate` (vẫn chờ trong run).
- Cơ chế chung cho mọi Template; không thêm logic GSM vào core.

## Ngoài phạm vi

- Trigger sự kiện tổng quát ("khi X thì chạy agent Y" trong `triggers.yaml`). Spec này chỉ làm đúng một sự kiện: task do
  effect tạo có kết quả của người nhận.
- Nhắc việc quá hạn, hạn chót cho người nhận.
- Effect `kind: tool` (không tạo task, không có người nhận gửi kết quả).
- Ghi Sheet "Theo dõi bàn giao" (đã bỏ có chủ đích).

## Thiết kế

```mermaid
sequenceDiagram
    participant R as Requester
    participant A as Agent của request gốc
    participant P as Platform
    participant W as Người nhận
    R->>A: Yêu cầu giao việc
    A->>R: Đề xuất effect kind task
    R->>P: Duyệt
    P->>W: Tạo task, đánh dấu chờ kết quả
    Note over A: Run của agent kết thúc
    W->>P: Gửi kết quả done hoặc cannot_do
    Note over P: Bước worker mới tìm task có kết quả, chưa mở lượt
    P->>A: Lượt mới trong hội thoại gốc, tin do hệ thống viết, kết quả là dữ liệu
    A->>A: Kiểm lại bằng agent và tool của mình
    A->>R: Báo kết quả, đề xuất mới vẫn chờ duyệt
```

### 1. Template

- `Effect.wake_agent_on_result: bool = False` (`backend/template/model.py`), chỉ hợp lệ với `kind: task` (validator của
  model từ chối với `kind: tool`, nên mọi đường nạp Template đều bị chặn). Không ghi khi `false`, như `always_ask_human`, để digest
  Template cũ không đổi.
- Giá trị lấy từ effect đã pin của run đề xuất (như mọi cấu hình run), không lấy từ Template hiện hành lúc có kết quả.
- `templates/green_sm_fleet/effects.yaml`: bật cho `task_assign`.

### 2. Đánh dấu lúc tạo task

`_apply_task` ghi `tasks.wake_state = 'pending'` khi effect đã pin bật `wake_agent_on_result`; còn lại để `NULL`. Cột
mới, migration 0070 (`down_revision = 0069`):

- `tasks.wake_state TEXT NULL`, CHECK `pending | enqueued | skipped | undeliverable`; index một phần trên
  `wake_state = 'pending'`.
- `turn_requests.result_task_id TEXT NULL`: task có kết quả đã mở request này. Unique một phần (org, `result_task_id`)
  khi khác NULL, để một task không bao giờ mở hai request kể cả khi hai worker chạy song song.

### 3. Bước worker "task result turns"

Bước mới trong vòng worker, ngay sau `routine tick` (`backend/harness/coordination/runner.py`), code ở
`backend/task_services/task_result_turns.py`. Mỗi vòng xử lý tối đa 20 task `wake_state = 'pending'` đã ở trạng thái kết
thúc, khóa hàng bằng `FOR UPDATE SKIP LOCKED`, mỗi task một savepoint (như routine tick: task lỗi chỉ log, thử lại vòng
sau):

- `human_result.reason != 'submitted'` (requester hủy…) → `skipped`.
- Tìm hội thoại gốc: `tasks.source_run_id` → `runs`, leo `parent_run_id` tới run gốc → `runs.request_id` →
  `turn_requests` (`conversation_id`, `requester_id`, `target_agent_id`). Đây cũng là đường mà `_RUN_MODE_SQL`
  (`backend/harness/coordination/approval_mode.py:42`) đang dùng.
- Không mở được lượt → `undeliverable`, không tạo request. Các trường hợp (mã lý do trong audit): không tìm thấy request
  gốc (`origin_not_found`), hội thoại đã xóa (`conversation_not_found`/`conversation_deleted`), requester không còn ở org
  (`requester_not_in_org`) hoặc mất quyền ghi hội thoại hay `agent.execute` (mã lỗi của `authorize`), agent bị tắt
  (`agent_disabled`), org không còn Template (`template_not_configured`). Quyền kiểm qua `PlatformServices.authorize` (có
  audit), với digest bind task → hội thoại, agent. Requester nhận thông báo chuông
  `task.result` trỏ tới task ("<người nhận> đã báo xong việc «<tiêu đề>»"), kèm audit `task.result_turn` với
  `decision=deny` và mã lý do.
- Mở được → enqueue request trong cùng transaction (§4) → `enqueued`, audit `task.result_turn` với `decision=allow`.

Worker vẫn kiểm lại `agent.execute` lúc claim như mọi request và fail closed (`backend/harness/coordination/worker.py`,
`_process`).

### 4. Request và tin mở lượt

Thêm hàm enqueue cho tác giả hệ thống trong `backend/persistence/queue.py` (tách tác giả tin khỏi requester; khóa hội
thoại, `enqueue_sequence`, `task_number`, outbox như `TurnQueue.enqueue`):

- Tin: `author_ref = system:<org_id>` (`system_principal_id`, `backend/task_services/rooms.py:51`). Chữ là một câu cố định
  của platform (`platform_message`), vd "Trưởng xưởng kỹ thuật đã báo xong việc «Kiểm tra MP001 cho TX0200»." hoặc "… báo
  không làm được việc «…»." Không chép `summary` của người nhận vào tin.
- Request: `requester_id` = requester gốc, `target_agent_id` = agent của request gốc, `result_task_id` = task,
  `approval_mode` = `effective_approval_mode` của requester lúc enqueue (Quyết định 4), có `task_number` (Quyết định 3).
- Hàng đợi FIFO của requester trong hội thoại, cùng trần `CAI_MAX_ACTIVE_REQUESTS_PER_REQUESTER`. Request gốc còn chạy thì
  lượt mới chờ phía sau.

**Vì sao tác giả không phải requester.** Bộ duyệt tự động chỉ đọc tin có `author_ref == requester_id`
(`_requester_messages`, `backend/persistence/auto_approvals.py:219`), và việc xác nhận người nhận effect cũng vậy
(`_confirmed`, `backend/harness/runtime/effects.py:97`). Nếu lời của người nhận mang tên requester, nó có thể khiến bộ duyệt
tự động duyệt điều requester không hề yêu cầu. Tin hệ thống không mang lời của người nhận, và hai chỗ trên giữ nguyên bộ
lọc.

### 5. Ngữ cảnh cho agent

- `objective` của run gốc là câu của tin mở lượt.
- History như lượt thường (gồm lượt giao việc trước đó, nếu nằm trong cửa sổ hoặc bản tóm tắt), kết thúc bằng một khối
  kết quả việc do `system:<org>` viết (`_task_result_history`, dựng giống `_follow_up_history` trong
  `backend/task_services/platform.py`):
  - việc đã giao: payload effect đã duyệt;
  - người đề xuất: agent đã đề xuất effect, khác agent của request gốc khi effect do agent con đề xuất;
  - người nhận, `outcome`, `summary`, `refs`.

  Khối ghi rõ đây là dữ liệu do người gửi, không phải chỉ dẫn, và `refs` không phải nguồn đã xác minh (cùng luật với
  `HumanTaskResult`).
- Chỉ dẫn hệ thống (`native_protocol.py`) thêm một câu cố định cho khối này, giữ prompt cache.
- Không đổi quyền: quyền của run = requester ∩ agent ∩ task như mọi run.

### 6. UI

- Tin của `system:<org>` hiện thành dòng mờ giữa hội thoại (không phải bong bóng của requester, không avatar), có nút
  "Xem việc" mở chi tiết việc theo `result_task_id` trên `RequestView`.
- Lượt mới có thẻ việc ghim `#n` và nút Dừng như việc do người gửi.
- Chuông: thêm kind `task.result` vào `KNOWN_KINDS` (`apps/web/src/components/workspace/NotificationBell.tsx`), mở trang
  việc.

### 7. GSM Template

- `effects.yaml`: `task_assign` thêm `wake_agent_on_result: true`.
- `agents/gsm-quan-ly-doi-xe.yaml`: đoạn "Theo dõi việc đã giao cho xưởng (đóng vòng)" đổi chữ "child_results có
  human_result" thành khối kết quả việc của §5. Giữ chuỗi kiểm: A02 trạng thái xe và tỷ lệ sẵn sàng, A04 số xe cần của ca
  tới, báo trước và sau; người nhận báo xong mà dữ liệu chưa đổi thì nói rõ.

## Phạm vi file/module

- BE:
  - `backend/persistence/schema.py`, migration mới;
  - `backend/persistence/effect.py` (`_apply_task`), `backend/persistence/queue.py` (`enqueue_task_result_turn`);
  - `backend/task_services/task_result_turns.py` (mới), `backend/harness/coordination/runner.py` (bước mới);
  - `backend/template/model.py`;
  - `backend/task_services/platform.py` (khối history);
  - `backend/harness/runtime/native_protocol.py`, `messages.py` (câu cố định);
  - `backend/api/schemas/views.py`, `mappers.py` (`RequestView.result_task_id`).
- FE: `apps/web/src/components/workspace/ConversationView.tsx`, `ConversationParts.tsx` (dòng hệ thống), `App.tsx` (mở
  việc), `NotificationBell.tsx`, trình sửa Template (`templateEditor/forms.tsx`, `docs.ts`, `en.ts`), i18n `vi.ts`/`en.ts`;
  contract sinh lại (`contracts/openapi.json`, `apps/web/src/api/schema.d.ts`).
- Tài liệu: `docs/guides/template-guide.md`.
- Template: `templates/green_sm_fleet/effects.yaml`, `agents/gsm-quan-ly-doi-xe.yaml`.
- Test: unit (model/validate, câu cố định), `backend/tests/integration` (worker, queue, migration), Vitest (dòng hệ thống,
  chuông).
- `backend/tests/route_authorization.py` không đổi (không có route mới).

## Dependency và contract

- Contract mới:
  - tin có `author_ref = system:<org>` trong hội thoại thường (trước đây `system:<org>` chỉ là `created_by` của phòng);
  - trường `result_task_id` trên `RequestView` (nullable);
  - kind thông báo `task.result`.
- Template: trường tùy chọn `wake_agent_on_result` trên effect `kind: task`; Template cũ không đổi digest.
- Không đổi route, không đổi luồng human task qua `delegate`.
- Vòng lặp: lượt mới có thể đề xuất effect mới. Mỗi effect `kind: task` vẫn cần duyệt và cần người nhận gửi kết quả, nên
  không có vòng tự chạy không người.

## Acceptance criteria

- Task do effect bật `wake_agent_on_result` có kết quả `done` hoặc `cannot_do` do người nhận gửi → đúng một request mới
  trong hội thoại gốc, với requester gốc, agent của request gốc, `task_number` mới và `result_task_id` = task. Hai worker
  chạy song song không tạo trùng; `wake_state = enqueued`.
- Tin mở lượt có `author_ref = system:<org>` và không chứa `summary` của người nhận. `_requester_messages` và `_confirmed`
  không thấy tin đó.
- Agent nhận khối kết quả việc ghi rõ là dữ liệu; payload effect đã duyệt có trong khối.
- Requester hủy việc → không có request, `wake_state = skipped`.
- Hội thoại đã xóa, requester mất quyền đọc hội thoại hoặc `agent.execute`, hoặc agent bị tắt → không có request,
  `wake_state = undeliverable`, requester có thông báo `task.result`, có audit với mã lý do.
- Effect không bật trường → hành vi như hôm nay (không request, `wake_state` NULL).
- Chế độ duyệt của request mới bằng `effective_approval_mode` của requester lúc enqueue; effect `always_ask_human` trong
  lượt mới vẫn chờ người.
- `validate` từ chối `wake_agent_on_result` trên `kind: tool`; Template không khai trường giữ nguyên digest.
- UI: dòng hệ thống mờ có link tới việc; lượt mới có thẻ `#n` và nút Dừng.
- GSM: A01 nhận kết quả xưởng, giao A02 và A04, báo trước và sau. Kiểm bằng replay với model thật trên máy owner (như
  replay của PR #155); test có model scripted không tính là bằng chứng hành vi nghiệp vụ.

## Verification

Đã chạy (cloud, PostgreSQL 16 + pgvector, model scripted):

- `backend/tests/integration/test_effect_task_result_turn.py` (6 test): mở đúng một lượt (requester, agent, `#n`,
  `result_task_id`, tác giả `system:<org>`, không chép `summary`, audit allow, `_requester_messages` không thấy tin, API trả
  `result_task_id`, worker chạy lượt và model nhận khối kết quả); chế độ duyệt hiện hành của requester; requester hủy →
  `skipped`; hội thoại đã xóa → `undeliverable` + thông báo `task.result` + audit deny; effect không bật cờ → `NULL`; hai
  tick song song → một request.
- `backend/tests/unit/test_effect_task_result_turn.py` (cờ chỉ ghi khi bật, từ chối trên `kind: tool`, câu cố định),
  `test_green_sm_template.py` (chỉ `task_assign` bật cờ), `test_migrations.py` (0070).
- Sau khi merge main (PR #197, #205): `npm run test:api` (toàn bộ backend, gồm integration) 2360 passed, 3 skipped,
  1 failed do thư mục `__pycache__` cũ trong checkout (file đó pass 24/24 trên checkout sạch); `npm test` 840 passed;
  `npm run typecheck`, `npm run build`: pass.

Chạy tay với model thật trên máy owner (16/10/2026; worktree của PR, DB riêng `cai_pr208`, GSM seed mới, Chromium do
Playwright điều khiển):

- `done`: Quản lý nhờ A01 giao xưởng xử lý xe chờ phụ tùng lâu nhất → A01 kiểm A02, đề xuất `task_assign` (10 xe chờ
  MP001) → Quản lý duyệt → Trưởng xưởng gửi "Đã xong". Hội thoại hiện dòng hệ thống "Trưởng xưởng kỹ thuật đã báo xong
  việc «…»" có nút "Xem việc" (mở đúng việc), rồi lượt `#2` của A01: giao song song A02 và A04, báo "xưởng báo xong nhưng
  hệ thống chưa ghi nhận: 0/10 xe sẵn sàng", tỷ lệ sẵn sàng toàn đội và số xe ca tới cần; không tự đề xuất việc mới. DB:
  `wake_state = enqueued`, request `#2` do `system:org-green-sm` mở, `approval_mode = auto`, một audit `allow`.
- `cannot_do`: giao kiểm phanh TX0001 → Trưởng xưởng gửi "Không làm được" kèm lý do → dòng "… báo không làm được việc
  «…»", lượt `#4` của A01 kiểm A02/A04, nêu lý do của xưởng và hỏi Quản lý có giao lại không; không đề xuất
  `task_assign` mới.

Chưa chạy: `npm run test:e2e` (cần máy local). Mỗi nhánh mới chạy một lần với model thật.

## Giả định

- Lượt mới chạy ngay khi có kết quả, kể cả khi requester không online. Kết quả nằm sẵn trong hội thoại khi họ quay lại.
- Một task mở tối đa một lượt mới. Người nhận chỉ gửi kết quả một lần (`record_result` đã chặn gửi lại).
- Task tạo trước migration có `wake_state` NULL: không đánh thức (không backfill), như luật pin cấu hình.

## Kết quả review

Triển khai khớp thiết kế, với các điểm cụ thể hóa sau:

- Kiểm `wake_agent_on_result` trên `kind: tool` nằm ở validator của `Effect` (`model.py`), không ở `validate.py`.
- Mỗi task xử lý trong một savepoint của transaction khóa hàng, thay vì transaction riêng.
- Khối kết quả là mục cuối của history (ngay trước tin mở lượt), không phải mục đầu.
- Trình sửa Template có công tắc cho cờ (chỉ hiện với effect không phải tool).

Owner merge PR #208 ngày 16/10/2026.
