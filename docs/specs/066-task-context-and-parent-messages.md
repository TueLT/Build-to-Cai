# SPEC 066 — Ngữ cảnh của việc giao và tin agent giao việc gửi vào luồng

- Trạng thái: **Draft** — đã chốt với người yêu cầu task (12/10/2026), đã triển khai (xem Ghi chú triển khai); chờ Project
  Lead duyệt.
- Issue/PR: bổ sung liên kết
- Owner và nhóm phối hợp: bổ sung (BE harness + FE)
- Người/ngày phê duyệt: chưa có
- Quyết định nền bị sửa: [Spec 055](055-rooms-and-agent-dialogue.md) §5 Q6/Q19 (trí nhớ của run con = mọi việc đã xong
  của agent đó trong hội thoại; tự liên kết "tiếp nối việc trước"). Liên quan: Spec 055 §4 (điều hướng run),
  [Spec 062](062-plan-step-cards-parallel-tasks.md) §5 (`task_join`, `#n`), Spec 037 (luồng việc của agent).

## Bối cảnh

Hiện nay (code tại `backend/task_services/platform.py` `history_for_child`, `backend/persistence/harness_stores.py`
`_previous_work`):

1. **Ngữ cảnh rò giữa các việc.** Khi A01 giao việc cho A02, run của A02 nhận làm history **mọi** việc đã xong trước đó
   của A02 trong hội thoại, có liên quan hay không (trần 40 tin / 40 000 ký tự). Ở phòng, không lọc theo requester: việc
   A02 làm cho B mang chữ của việc A02 đã làm cho A (chỉ bỏ tin trích nguồn B không đọc được).
2. **Liên kết tự động, giao diện rời.** Platform tự điền `reference_assignment_ids` = việc đã xong gần nhất của cùng agent;
   web chỉ hiện nhãn "tiếp nối việc trước", còn luồng là luồng mới. Agent nhớ nhưng màn hình tách ra.
3. **Không nhắn được vào việc đã giao qua A01.** A01 chỉ có `delegate` (việc mới) và `answer_child` (khi con hỏi). Người
   dùng gửi `@A01 …` lúc việc `#n` đang chạy thì thành chỉ dẫn cho run của A01 (`task_join`), nhưng A01 đang
   `waiting_children` nên chỉ đọc sau khi các con xong, và không có cách đẩy tin vào luồng của A02. Người dùng chỉ nhắn
   thẳng được ở khung soạn của luồng (điều hướng khi đang chạy, hỏi tiếp khi đã xong — A01 không thấy các tin này).

## Chuẩn ngành (nghiên cứu 12/10/2026)

| Hệ thống | Ngữ cảnh của agent nhận việc | Tiếp tục / nhắn vào việc đã giao |
|---|---|---|
| Claude Code subagents | "Each subagent invocation creates a new instance rather than continuing an earlier one" — không thấy history của cha; cha viết tin giao việc | Tiếp tục **rõ ràng**: cha nhận agent ID khi con xong, gọi `SendMessage({to: id})` thì con chạy tiếp với toàn bộ transcript cũ |
| OpenAI Agents SDK handoffs | Mặc định chuyển toàn bộ hội thoại; `input_filter` / `nest_handoff_history` để lọc hoặc tóm tắt | Handoff chuyển quyền điều khiển; muốn chỉ truyền dữ liệu có cấu trúc thì dùng `Agent.as_tool(parameters=…)` |
| Google ADK | `AgentTool`: agent chạy trong session riêng, không thấy history hay state của cha, nhận đủ thông tin trong một lời gọi | Sub-agent (transfer) nhận cả hội thoại và trả lời trực tiếp người dùng |
| LangGraph supervisor | `output_mode`: `last_message` (mặc định ở bản JS) hoặc `full_history` khi đưa kết quả con về cha | Supervisor gọi lại agent qua handoff tool |

Điểm chung: **mô hình "agent như tool / subagent" (giống A01 → A02 của cAI) mặc định ngữ cảnh sạch**; tiếp tục một việc
cũ là hành động **chủ động** của bên giao, nhắm đúng một việc (ID), không tự gom mọi việc cũ.

Nguồn:
- [Claude Code — Create custom subagents](https://code.claude.com/docs/en/sub-agents) (fresh instance; resume bằng
  `SendMessage` với agent ID; transcript giữ nguyên)
- [OpenAI Agents SDK — Handoffs](https://openai.github.io/openai-agents-python/handoffs/) và
  [handoff filters](https://openai.github.io/openai-agents-python/ref/extensions/handoff_filters/)
- [Google Cloud — Where to use sub-agents versus agents as tools](https://cloud.google.com/blog/topics/developers-practitioners/where-to-use-sub-agents-versus-agents-as-tools)
- [LangGraph supervisor — OutputMode](https://reference.langchain.com/python/langgraph-supervisor/supervisor/OutputMode)

## Mục tiêu

1. Việc giao mới **mặc định không mang** trao đổi của việc cũ; agent nhận chỉ có brief của bên giao (+ `input_refs`).
2. Bên giao **chủ động tiếp tục** đúng một việc đã xong của cùng agent → việc tiếp nối nằm **trong cùng luồng**, agent
   nhận mang trao đổi của chính việc đó.
3. Bên giao **nhắn vào việc đang chạy** của agent nó đã giao (chỉ dẫn), kể cả khi tin đến từ người dùng qua `@A01`.
4. Luồng trên web phản ánh đúng: một chuỗi việc tiếp nối = một luồng; tin của A01 gửi vào luồng hiện trong luồng.

## Ngoài phạm vi

- Chuyển quyền điều khiển hội thoại cho agent con (kiểu handoff/transfer trả lời thẳng người dùng).
- Tóm tắt tự động trao đổi cũ khi tiếp nối (dùng trần history hiện có; compaction là việc riêng trong backlog).
- Cho A01 thấy các tin người dùng hỏi tiếp trực tiếp trong luồng (xem Câu hỏi mở 3).
- Đổi luật phân quyền: mọi đường dùng đúng quyền hiện có (`agent.execute` của chuỗi, `request.reply`, quyền nguồn).
- Nhắn vào việc của **cháu** (A02 → A03): A01 chỉ nhắn việc nó giao trực tiếp; A02 tự dùng cùng cơ chế với việc của nó.

## 1. Ngữ cảnh mặc định: sạch (sửa Spec 055 Q6/Q19)

- `history_for_child` trả `[]` cho việc giao mới **không** có `continue_task`. Agent nhận chỉ thấy brief (`objective`),
  `input_refs`, requester và scope như hiện nay.
- Bỏ tự điền `reference_assignment_ids` trong `PgAssignmentStore.create` (`_previous_work`); cột giữ nguyên, chỉ được
  điền từ `continue_task` (§2). Dữ liệu cũ giữ nguyên, không backfill.
- Mô tả `objective` của `delegate` giữ câu "bên nhận không thấy hội thoại của bạn" (đã có) — giờ đúng cả với việc cũ.
- Memory của agent (Spec 063 C6, `/memories/shared`, `/memories/user`) không đổi: đó là kênh nhớ lâu dài chủ động.

## 2. Tiếp tục một việc đã xong: `continue_task`

- `_AssignmentArgs` thêm trường tùy chọn `continue_task: string | null` = `assignment_id` của **một** việc đã xong
  (`completed`, cũng nhận `partial`/`failed` nếu run con đã kết thúc) mà bên giao đã giao trước đó trong **cùng hội thoại**
  cho **cùng** `target_agent_id`.
- Model biết các việc có thể tiếp nối qua ngữ cảnh của lượt: danh sách ngắn "việc đã giao trong hội thoại" (assignment_id,
  agent, tên ngắn, trạng thái, giờ) — tối đa N gần nhất (env, mặc định 10), như `running_tasks` của Spec 062.
- Kiểm tra (fail-closed, lỗi về model như lỗi args hiện nay): việc tồn tại, cùng conversation, cùng agent đích, đã kết
  thúc, bên giao là agent gốc của việc đó hoặc cùng agent gốc; **ở phòng: requester gốc của việc cũ = requester hiện tại**
  (đóng đường rò ở Bối cảnh 1 — xem Câu hỏi mở 1).
- Khi hợp lệ: `reference_assignment_ids = [continue_task]`; việc mới **thuộc cùng luồng** (`thread_root_id` = luồng của
  việc cũ, hoặc tương đương — chi tiết lưu trữ chốt lúc triển khai, ưu tiên không đổi khóa `thread_id` của tin);
  history của run con = trao đổi của **chuỗi việc tiếp nối đó** (theo luật `_work_history` hiện có: tin của agent, kiểm
  quyền nguồn theo requester hiện tại, trần history), không có việc khác.
- Một chuỗi tiếp nối không giới hạn số lần; history dùng trần hiện có (tin vượt trần thành dòng ghi chú như nay).

## 3. Nhắn vào việc đang chạy: `task_message`

- Built-in control mới `task_message(assignment_id, text)` cho agent có `delegates`: gửi một chỉ dẫn vào việc **đang
  chạy** mà chính run này đã giao (con trực tiếp). Dùng đúng cơ chế điều hướng Spec 055 §4 (tin `guidance` cho riêng run
  con, runner đưa vào history ở bước kế tiếp của con), tác giả = agent giao việc, `addressed_to` = agent con, `thread_id`
  = luồng của việc. Không phải lời gọi duy nhất của lượt; run cha tiếp tục chờ con sau đó.
- Việc đã kết thúc → lỗi về model kèm gợi ý dùng `delegate` với `continue_task`.
- **Đánh thức A01 khi có chỉ dẫn lúc đang chờ con.** Hiện run `waiting_children` chỉ chạy lại khi con xong hoặc con hỏi
  (`answer_child`). Thêm: chỉ dẫn mới cho run cha (người dùng `@A01 …` qua `task_join`/`#n`, hoặc `POST /runs/{id}/guidance`)
  đánh thức run cha **một lượt** ở pha mới `guidance_waiting` — giống pha `answer_child`: model thấy chỉ dẫn + danh sách
  việc đang chạy và chỉ được chọn `task_message` (một hoặc nhiều), `ask_requester`, hoặc tiếp tục chờ (không giao việc
  mới, không trả kết quả cuối trong pha này). Sau lượt đó run quay lại `waiting_children`. Dừng/hủy việc vẫn qua đường
  dừng hiện có (Spec 055 §4), không qua `task_message`.
- Giới hạn: số `task_message` mỗi run (env, mặc định 10) để tránh vòng lặp; tính vào ngân sách bước của cây (Spec 036).

## 4. Web

- Luồng (`TaskPanel`): một chuỗi việc tiếp nối hiện **trong một luồng**: các đoạn việc nối nhau bằng vạch "tiếp nối" (như
  vạch hỏi tiếp của người dùng hiện nay), đầu đoạn là brief của lần giao đó. Tin `task_message` của A01 hiện trong luồng
  như tin điều hướng ("A01 → @A02 …").
- Luồng chính: lần giao tiếp nối vẫn là một thẻ việc (không số) mở **cùng luồng**; nhãn "tiếp nối việc trước" chỉ còn ở
  đầu đoạn trong luồng. `task_message` là một dòng vết của A01 ("Nhắn @A02: <câu đầu>"), bấm mở luồng.
- Việc giao mới không tiếp nối: luồng mới, không nhãn.

## Phạm vi file/module (dự kiến)

- `backend/harness/runtime/native_protocol.py` (`_AssignmentArgs.continue_task`, control `task_message`, pha
  `guidance_waiting`, mô tả), `types.py` (context: danh sách việc đã giao, outcome mới), `openai_model.py`/`transcript.py`
  nếu outcome mới cần.
- `backend/harness/coordination/graphs.py`, `orchestrator.py`, `runner.py` (đánh thức cha khi có chỉ dẫn lúc chờ con;
  áp `task_message` thành guidance của run con; history con theo `continue_task`).
- `backend/task_services/platform.py` (`history_for_child` mặc định rỗng, history theo chuỗi tiếp nối, kiểm requester ở
  phòng), `backend/persistence/harness_stores.py` (bỏ `_previous_work`), `agent_threads.py` (luồng theo chuỗi).
- Migration nếu cần cột liên kết luồng (số kế tiếp sau head hiện tại); `contracts/openapi.json` + `schema.d.ts` nếu view
  luồng đổi.
- Web: `TaskPanel.tsx`, `StepCards.tsx`, `ConversationView.tsx`, `TurnTrace.tsx`, i18n.
- Docs: `docs/implementation/` (mục mới trong `platform-core.md`), ghi chú sửa đổi ở Spec 055 §5.

## Dependency và contract

- Tool schema của model đổi (thêm trường tùy chọn, thêm control): tương thích ngược với run cũ — run đã pin snapshot vẫn
  chạy; pha mới chỉ có ở graph mới.
- Không route mới cho người dùng (`task_message` là control của agent; chỉ dẫn của người dùng vẫn qua route guidance /
  `task_join` hiện có). Nếu view luồng đổi shape thì cập nhật contract + chạy contract check.
- Phân quyền không đổi: `task_message` chỉ tới con trực tiếp của run; requester ∩ agent như mọi bước.

## Acceptance criteria

1. A01 giao A02 việc X, rồi ở lượt sau giao A02 việc Y không `continue_task` → history của run A02 (việc Y) rỗng; không có
   nhãn "tiếp nối"; luồng mới.
2. A01 giao A02 việc Y với `continue_task` = X → run A02 có trao đổi của X (brief, kết quả, hỏi/đáp) và không có việc khác
   của A02; trên web Y nằm cùng luồng với X sau vạch "tiếp nối".
3. `continue_task` sai (việc của agent khác, hội thoại khác, việc chưa xong, ở phòng việc của requester khác) → lỗi args
   về model, không tạo việc, không lộ nội dung việc kia.
4. Người dùng gửi `@A01 bảo A02 chỉ xem KV01` khi `#n` đang chờ A02 → A01 được đánh thức một lượt, gọi `task_message`; run
   A02 nhận chỉ dẫn ở bước kế tiếp; luồng của A02 hiện "A01 → @A02 …"; A01 quay lại chờ.
5. `task_message` tới việc đã xong / không phải con trực tiếp → lỗi về model; vượt giới hạn mỗi run → lỗi, run không lặp.
6. Run cũ (pin trước spec) chạy hết theo hành vi cũ; tin/luồng cũ hiển thị như nay.

## Verification

- Unit: args/validation `continue_task`, `task_message`; history con mặc định rỗng; history theo chuỗi; pha
  `guidance_waiting` chỉ cho phép các control đã nêu.
- Integration (test:db, model scripted): AC 1–5; phòng hai requester cho AC 3.
- Vitest: luồng gộp chuỗi tiếp nối, tin `task_message` trong luồng, dòng vết ở luồng chính.
- Live (model thật): AC 2 và AC 4 với Green SM (A01 → A02), ghi kết quả vào mục Kết quả review — **chưa chạy**.

Đã có (model scripted, dữ liệu tổng hợp — chứng minh luồng platform, không chứng minh model thật chọn đúng lúc):
`backend/tests/unit/test_task_context.py` (args/validation, lượt chỉ dẫn chỉ cho phép ba lựa chọn, đánh thức trong lượt
và qua đường worker, lỗi/việc đã xong, trần mỗi run, liên kết chuỗi), `backend/tests/integration/test_task_context_flow.py`
(AC 1–6 trên PostgreSQL + runner thật, phòng hai requester, quét worker khi cây ổn định),
`test_child_parent_dialogue_flow.py` (lượt 2 dùng `continue_task`), `test_migrations.py` (0064),
`apps/web/src/components/workspace/TaskChain.test.tsx` (chuỗi trong một luồng, "A01 → @A02", dòng vết "Nhắn @A02").

Chạy một lần đủ bộ (12/10/2026): `test:api` 2129 passed; `test:db` 901 passed, 2 failed — `test_green_sm_flow::
test_shift_start_routine_a05…` (baseline đã biết) và `test_template_platform::test_template_org_end_to_end…` (routine
`weekly-check` của `test_template_config` còn trong DB của cùng worker; chạy lại riêng file: 6 passed); vitest 597 passed;
`npm run build` OK. Không chạy E2E.

## Quyết định (12/10/2026, người yêu cầu task)

1. Ở phòng: **chỉ tiếp nối việc của cùng requester** (requester gốc của việc cũ = requester hiện tại); khác → lỗi args.
2. **A01 tự quyết** tiếp nối: model thấy danh sách việc đã giao trong hội thoại và đặt `continue_task` khi việc mới nối
   tiếp một việc trong đó; skill `planning-work` của Template có thể hướng dẫn thêm.
3. Tin người dùng hỏi tiếp trực tiếp trong luồng: A01 không thấy — để sau (Ngoài phạm vi).
4. `task_message`: **chỉ dòng vết** "Nhắn @A02: …" dưới A01 (bấm mở luồng), không thêm câu trả lời ở luồng chính.

## Ghi chú triển khai (sửa đổi 12/10/2026)

Chi tiết code: [platform-core §58](../implementation/platform-core.md). Điểm chốt lúc triển khai và chỗ lệch so với bản
draft:

1. **Lưu chuỗi.** `assignments.thread_root_id` (migration 0064) = việc đầu của chuỗi; `thread_id` của tin giữ nguyên là
   assignment của từng lần giao. API trả `thread_root_id` trong `AgentThreadSummary`; web gộp theo đó. Liên kết tự điền cũ
   (Spec 055 Q19) không có `thread_root_id` nên vẫn hiện như trước (luồng riêng, nhãn ở meta).
2. **Run cũ (AC 6).** Snapshot của run mới pin `task_context: "fresh"`; run pin trước spec (không có field) giữ tự liên
   kết + trí nhớ cũ. Graph dùng chung code (không tăng `GRAPH_VERSION`, chỉ thêm node), nên run cũ đang chờ con cũng có
   lượt chỉ dẫn mới nếu có chỉ dẫn gửi cho nó sau khi nâng cấp.
3. **`task_message` không phải hành động "đứng một mình"**: nhiều lời gọi trong một response gộp thành một outcome; chỉ gọi
   được ở lượt `guidance_waiting` (ngoài lượt đó run giao việc không có con đang chạy). "Tiếp tục chờ" là control mới
   `keep_waiting`. Chỉ protocol native có hai function này.
4. **Đánh thức có hai đường** (lệch brief "thêm vào vòng worker"): cả cây chạy trong một lượt worker giữ lease request gốc,
   nên quét của worker chỉ tới khi cây ổn định (con chờ người/provider). Vì vậy thêm hook ở đầu mỗi lượt model của run con
   (`runner.GuidanceWakeHook`): lượt chỉ dẫn của run tổ tiên chạy đồng bộ (context riêng, cùng fence của lượt) rồi run con
   đọc chỉ dẫn ngay ở bước đó. Quét worker (`interrupted_step` bước `guidance`) vẫn có cho cây ổn định. CAS `waiting_children
   → running` + `runs.guidance_seen_revision` (migration 0064) bảo đảm một lượt mỗi chỉ dẫn.
5. **Chỉ dẫn của agent giao việc trong history của con** dùng câu platform riêng (`run.parent_guidance`), không bị gom vào
   `requester_guidance` của kết quả con. Idempotent theo `idempotency_keys` (operation `run.task_message`), audit
   `run.task_message_sent` (actor = agent giao việc).
6. **Phòng.** Ngoài kiểm ở graph (lỗi về model), orchestrator kiểm lại lúc ghi assignment (sai → giao như việc mới, log)
   và trí nhớ của chuỗi lọc từng việc theo requester gốc.
7. **Web.** Sidebar danh sách việc vẫn liệt kê từng lần giao (mở việc nào cũng hiện cả chuỗi). "Hỏi tiếp" trong luồng của
   chuỗi gắn với đoạn mới nhất; history của lượt hỏi tiếp chỉ có đoạn đó.
8. Moderator tranh luận đang chờ một vòng: chỉ dẫn chỉ được đánh dấu đã thấy (vào history ở lượt model kế tiếp), không có
   lượt chỉ dẫn.

## Kết quả review

Chưa có.
