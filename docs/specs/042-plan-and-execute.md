# SPEC 042 — Lập kế hoạch rồi làm (plan & execute): kế hoạch được duyệt trước, tiến độ theo bước

> Tên tool đổi theo [Spec 063](063-tools-skills-naming-and-capabilities.md): tool `plan` / function `propose_plan` → `plan_update`.

> Bị thay một phần bởi [Spec 062](062-plan-step-cards-parallel-tasks.md) (sửa đổi 10/10/2026): khối `planning:` của
> Template (`mode`, `min_steps`, `max_revisions`, `explore_before_plan`) và cổng kế hoạch (bắt lập kế hoạch, chặn việc giao
> ngoài kế hoạch) đã bỏ — kế hoạch là built-in tool `plan` + skill của Template; cách hiện kế hoạch (tin chữ + thẻ bước).

- Trạng thái: **Draft (đã cài đặt, chờ Project Lead duyệt)**.
- Nhánh: chưa tạo.
- Quyết định nền: [Spec 015](015-unified-agent-graph.md) (graph hợp nhất, delegation bền), [Spec 009 §6](009-platform-core.md)
  (cổng "có điều tra không?"), Phase H (duyệt một bước, `harness/runtime/step_approval.py`), [Spec 036](036-run-budgets.md)
  (kết quả một phần), [Spec 037](037-agent-threads.md) / [Spec 040](040-clean-main-conversation.md) (trao đổi giữa agent, thẻ
  giao việc, hội thoại chính gọn), [Spec 025](025-run-activity-timeline.md) (dòng hoạt động),
  [basic-conversation-flows](../implementation/basic-conversation-flows.md), [followup-delegation-flow](../implementation/followup-delegation-flow.md).
- Liên quan: Spec 043 (native function calling, song song) sinh function từ các outcome nội bộ qua registry, nên
  `plan_proposal` sẽ thành một native function mà spec này không phải nối tay.
- Yêu cầu của Project Lead (từ một run GSM thật): "agent điều phối nhảy thẳng vào làm mà không xác nhận kế hoạch với
  người dùng; bảng tiến độ hiện 6 bước, đang ở bước 2 nhưng tôi không biết bước 1 đến 6 là gì".

## Vấn đề

1. A01 giao việc song song cho A02/A03/A04 ngay lượt đầu; người dùng không thấy và không sửa được hướng làm trước khi
   agent tốn lượt model, token và thời gian của cả cây.
2. Bảng "Tiến độ" (`RunStepsPanel.buildStages`) dựng máy móc: "nhận việc" + một chấm mỗi run con (kể cả run lỗi rồi giao
   lại) + "kết luận", nhãn ẩn (`hideLabels`). Số bước đổi theo số run con, không phải theo kế hoạch; người xem không biết
   mỗi chấm là gì; run giao lại sau lỗi thành một chấm mới.

## Chuẩn ngành

"Plan & Execute" / "plan mode" (Cursor, Devin, Replit và các sản phẩm agent khác): agent chia mục tiêu thành kế hoạch có
thứ tự, hiện thẻ kế hoạch (tiêu đề + các bước) để người dùng xem / sửa / duyệt **trước mọi side effect**, rồi làm theo
kế hoạch và hiện tiến độ từng bước; lỗi gắn với bước.

- AI UX Playground, Suggest / Confirm / Execute: "Show the steps before side effects", "Approve and skip are first-class.
  The staged step stays inspectable until a decision", "Step status replaces a silent autopilot. People should see what
  finished and what is next" — https://aiuxplayground.com/pattern/plan-execute .
- Shape of AI, Action plan: "AI lay out its intended steps before it runs, giving users a chance to confirm or adjust";
  "Make plans modifiable"; chế độ *contractual* bắt người dùng xác nhận trước việc tốn tài nguyên; kế hoạch dùng làm
  khung theo dõi tiến độ khi chạy — https://shapeof.ai/patterns/action-plan .
- Searchable, Agent Plan Mode: thẻ kế hoạch (tiêu đề + các bước theo thứ tự), người dùng sửa rồi duyệt trước khi agent
  làm; "Agents that jump straight into the work waste two things: credits and trust" —
  https://www.searchable.com/blog/introducing-agent-plan-mode .
- Smashing Magazine, "Beyond Generative": mức tự chủ "Plan-and-Propose" — "generates a multi-step strategy … presents the
  full plan for human review", kế hoạch phải dễ hiểu và sửa được —
  https://smashingmagazine.com/2026/01/beyond-generative-rise-agentic-ai-user-centric-design/ .

## Mục tiêu

1. Agent bật chế độ kế hoạch đề xuất kế hoạch (tiêu đề, phạm vi, các bước có agent nhận và kết quả mong đợi, giả định,
   câu hỏi mở); run dừng chờ con người **duyệt / sửa rồi duyệt / từ chối kèm lý do** trước khi có việc được giao hay
   effect được đề xuất.
2. Kế hoạch đã duyệt dẫn việc thực hiện: mỗi việc giao gắn một bước; giao lại sau lỗi vẫn ở trong bước đó; đổi hướng giữa
   chừng phải qua kế hoạch sửa đổi (duyệt lại khi đổi bước/agent).
3. Bảng Tiến độ hiện các bước của kế hoạch đã duyệt kèm nhãn và trạng thái; thẻ giao việc ghi bước của nó.
4. Template chỉ cấu hình (`planning` của agent); mặc định tắt, Template khác không đổi.

## Ngoài phạm vi

- Người dùng tự bật chế độ kế hoạch cho một tin nhắn (kiểu `/plan`); kế hoạch cho việc giao cho người (human task) là một
  bước (bước chỉ nhận agent; xem Q42.3).
- Tín hiệu trạng thái bước tường minh từ model (bước agent tự làm suy ra theo thứ tự, §5).
- Mục "Nguồn tham chiếu" của bảng bên phải (Q40.2 của Spec 040) — không đổi.
- Native function calling (Spec 043).

## 1. Outcome `plan_proposal`

`harness/runtime/types.py`:

- `PlanContent`: `title` (1–300), `scope` (≤ 2000), `steps` (1–`PLAN_MAX_STEPS` = 12; `PlanStep{step_id, title,
  agent_ref|null, expected_output}`), `assumptions`, `open_questions` (≤ 10 dòng, không rỗng). Validator: tiêu đề kế
  hoạch và từng bước không rỗng, `step_id` không trùng (`^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$`).
- `PlanProposalOutcome(PlanContent)` với `outcome_kind = "plan_proposal"`, thêm vào union `Outcome`.
- Agent nhận của bước kiểm ở harness (`planning.validate_plan`) vì cần danh sách delegate: `agent_ref` phải là chính agent
  (chuẩn hóa thành `null` = tự làm) hoặc một agent trong `delegates` của nó; sai → trả lại model kèm lỗi (đếm vào giới hạn
  nhắc, §3).
- `DelegationRequest.plan_step_id: str | None` (bước mà việc giao thực hiện).
- Envelope decision mode (`openai_model._Decision`): `outcome_kind` thêm `plan_proposal`; field nullable `plan_title`,
  `plan_scope`, `plan_steps[{step_id, title, agent_ref, expected_output}]`, `plan_assumptions`, `plan_open_questions`
  (mặc định null). Scripted model: outcome đi qua như mọi outcome; `when`/`unless` nhận `plan`.

## 2. Chờ duyệt kế hoạch

**Quyết định: dùng lại wait `approval` + proposal**, action `plan.approval` (có dấu chấm, như `step.approval`), payload
`PlanApprovalPayload{title, summary, agent_id, plan, allowed_agents, revision_of, diff}`. Lý do: cùng governance với mọi
phiếu duyệt — chỉ con người duyệt, người duyệt là requester (`PgProposalRecorder`), digest nội dung, notification,
audit `approval.decided`, hết hạn theo `CAI_APPROVAL_TTL_HOURS`, worker resume bằng decision đúng wait/revision. Không cần
wait_reason mới.

- Một proposal mỗi run: `proposal_id = <run>:plan`; mỗi bản agent đề xuất là một revision (`wait_id`/`wait_revision` =
  proposal/revision, API trả về; FE không tự suy ra).
- Run con có kế hoạch: phiếu thuộc run con (approval thuộc run con, root `waiting_children`), hiện ở hội thoại chính như
  câu hỏi/phiếu duyệt của agent con (Spec 037).
- Câu ở hội thoại (`output.question`): tiêu đề + các bước đánh số kèm agent + giả định + câu hỏi mở (đọc được ở kênh chỉ có
  chữ như Telegram). Web hiện thẻ kế hoạch và chỉ giữ dòng đầu của bong bóng.

Quyết định của người duyệt (`POST /approvals/{proposal_id}/decisions`):

| Thao tác | Choice | Kết quả |
| --- | --- | --- |
| Duyệt | `approve` | Bản đề xuất là kế hoạch được duyệt |
| Sửa rồi duyệt | `approve` + `plan` | **Bản người duyệt sửa là kế hoạch được duyệt** (`edited`); lưu ở `decisions.payload`, audit `plan.edited` (digest bản sửa) |
| Từ chối kèm lý do | `revise` + `comment` | Agent lập lại (phase `plan_decided`, feedback = lý do) → revision mới; tối đa `max_revisions` lần, quá thì yêu cầu dừng (`plan: not_approved`) hoặc giữ kế hoạch đã duyệt nếu đang là bản sửa đổi |
| Từ chối (dừng) | `reject` | Kế hoạch đầu: yêu cầu dừng, không có việc nào được giao (`plan: rejected`); bản sửa đổi giữa chừng: giữ kế hoạch đã duyệt |

Kiểm bản sửa ở API (sau khi xác nhận đúng người duyệt): chỉ phiếu `plan.approval`, chỉ với `approve`, đúng hình dạng
`PlanContent`, agent của bước thuộc `allowed_agents` đã bind digest của phiếu → sai là 422 `invalid_plan_edit` /
`plan_edit_not_allowed`. Graph kiểm lại (fail closed `plan_edit_invalid`). Duyệt kế hoạch không cấp quyền: việc giao vẫn
qua kiểm `agent.execute` và tuyến delegate của orchestrator. Duyệt kế hoạch (người duyệt = requester) cũng là xác nhận
của cổng "có điều tra không?" (như duyệt một bước giao việc).

## 3. Cổng kế hoạch (sàn của platform)

`planning.gate_notice` chạy trên mọi outcome của agent bật planning; outcome bị chặn không được làm, lượt model kế tiếp
(phase `plan_decided`) nhận thông báo; quá 2 lần nhắc trong run → run `failed` (`plan_required` / `plan_invalid` /
`plan_not_enabled`).

- **Chưa có kế hoạch được duyệt, `mode: required`:** đơn vị việc = assignment (agent/người) + proposal effect. Đã dùng +
  việc mới ≥ `min_steps` → chặn ("cần kế hoạch"); mở tranh luận → chặn; `explore_before_plan: false` → chặn gọi tool.
  Dưới ngưỡng (ví dụ một lần giao việc cho một miền) thì làm thẳng, **không có thẻ kế hoạch**. Hỏi requester (`input`) và
  trả kết quả luôn được.
- **Quyết định: được dùng tool chỉ đọc để lập kế hoạch** (mặc định `explore_before_plan: true`): tool connector là R/RX,
  ghi chỉ qua effect đã duyệt, nên đọc danh mục/dữ liệu để kiểm phạm vi không có side effect; không giao việc trước khi
  kế hoạch được duyệt (vượt ngưỡng).
- **Đã có kế hoạch được duyệt (mọi mode):** mỗi việc giao phải gắn một bước — `plan_step_id` do model ghi (bước tồn tại,
  agent nhận đúng agent của bước), hoặc platform tự gắn khi agent nhận khớp đúng một bước chưa xong. Không gắn được →
  chặn, yêu cầu kế hoạch sửa đổi.
- `mode: optional`: không chặn trước kế hoạch; agent tự đề xuất khi thấy cần; sau khi duyệt, luật gắn bước như trên.
- Agent không bật planning: `plan_proposal` bị trả lại một thông báo; mọi hành vi khác như trước.

**Template A01 (GSM): quyết định "model quyết định + sàn của platform"**, không bắt kế hoạch cho mọi yêu cầu: instruction
nói khi nào lập kế hoạch (nhiều agent / nhiều bước: tìm nguyên nhân, lập lịch/phương án, vòng xác nhận), sàn
`min_steps: 2` bảo đảm mọi yêu cầu cần từ 2 việc giao trở lên đều qua kế hoạch; câu hỏi một miền (một lần giao) không có
thẻ kế hoạch. Bắt kế hoạch cho mọi yêu cầu (`min_steps: 1`) sẽ hiện thẻ cho cả câu hỏi đơn giản — trái yêu cầu.

## 4. Kế hoạch sửa đổi giữa chừng

Agent trả `plan_proposal` khi đã có kế hoạch được duyệt = bản sửa đổi (revision kế tiếp, `revision_of`, `diff`
theo `step_id`: thêm / bỏ / đổi agent / đổi thứ tự / sửa câu chữ).

- **Quyết định: đổi bước hoặc agent (thêm, bỏ, đổi agent, đổi thứ tự) → phải duyệt lại**; chỉ sửa câu chữ (tiêu đề, kết
  quả mong đợi, giả định) → áp dụng ngay, ghi `approval: not_required`, thẻ ghi rõ.
- Giao việc ngoài kế hoạch bị chặn kèm yêu cầu sửa đổi, nên agent không âm thầm đổi hướng (ví dụ: agent con lỗi, A01 muốn
  giao cho agent khác → bản sửa đổi đổi agent của bước → người duyệt xem diff).
- Lần giao cũ trỏ bước đã bị bỏ thì không còn trong tiến độ; lần giao của bước giữ nguyên `step_id` vẫn tính.

## 5. Trạng thái từng bước (một luật cho graph và API)

`planning.step_statuses(plan, attempts, outcome_of, run_status, partial)`; `attempts` = lần giao của từng bước (bước,
`delegation_key` lưu, agent nhận), ghi ở node `link_plan` trước khi chờ con (key tính như `await_children`, nên giao lại
cùng key là lần mới `key#2` của cùng bước).

| Bước | Trạng thái |
| --- | --- |
| Có việc giao | theo lần giao gần nhất: chưa có kết quả → `in_progress`; xong → `done`; kết quả một phần (Spec 036) → `partial`; lỗi / người nhận không làm được → `failed`. Giao lại sau lỗi: cùng bước, `attempts` + 1 |
| Agent tự làm (`agent_ref` null) | `done` khi bước sau đã có việc giao hoặc run kết thúc với kết quả (`partial` nếu kết quả một phần); `in_progress` khi là bước đầu chưa xong, các bước trước đã xong và không có việc giao đang chạy |
| Chưa bắt đầu | `pending` |
| Run lỗi/bị hủy | bước đang làm → `failed` |

Context lượt model mang `plan` (bản đã duyệt + trạng thái từng bước, hoặc bản đang chờ/đang lập lại) và `planning`
(mode, ngưỡng, còn bao nhiêu lần lập lại); dữ liệu, không phải chỉ dẫn hệ thống. Instruction chung (platform, không theo
use case) hướng dẫn hình dạng kế hoạch và làm theo kế hoạch.

## 6. Lưu trữ (migration 0035)

- `run_plans(run_id PK, org_id, agent_id, status, plan JSONB, created_at, updated_at)`, FK `(org_id, run_id)` → `runs`;
  `plan` = `PlanState` (bản đã duyệt, bản đang chờ, `last_revision`, số lần lập lại, `attempts`). Orchestrator ghi sau
  mỗi lượt graph (`PlanRecorder`, như `DebateRecorder`), nguồn sự thật là checkpoint; đổi trạng thái/revision ghi audit
  `plan.<status>` (actor = agent, chỉ ID + revision).
- `decisions.payload JSONB NULL`: bản kế hoạch người duyệt sửa (append-only như decision). Worker đọc kèm decision và
  chuyển vào `DecisionInput.plan`.
- Lịch sử các bản đề xuất ở `proposals` (`<run>:plan`, revision) + `decisions`. Đánh số 0035 (0034 là `tool_call_subject` của Spec 032).
- Không tăng `GRAPH_VERSION`: chỉ thêm node/edge/field state mới, tên node cũ không đổi, agent không bật planning đi đúng
  đường cũ; run đang dở resume được.

## 7. API

- `RunView.has_plan`.
- `GET /runs/{run_id}/plan` → `PlanView{run_id, agent_ref, plan_id, status, approved, pending, pending_decision, decisions,
  updated_at}`; `PlanVersionView{revision, title, scope, steps[PlanStepView{step_id, number, title, agent_ref,
  expected_output, status, attempts, thread_ids}], assumptions, open_questions, edited, approval, diff}`;
  `pending_decision{proposal_id, revision, version, expires_at, approver_ref, can_decide, allowed_agents}`;
  `decisions[{revision, choice, actor_ref, comment, edited, decided_at}]` (ai quyết định). Quyền đọc như `GET /runs/{id}`
  (qua `PlatformServices.get_run` → `authorize`, có audit); 404 khi run không có kế hoạch. Trạng thái bước suy ra lúc đọc
  từ `attempts` + assignment/run con hiện tại (cập nhật ngay khi run con đổi trạng thái).
- `DecisionCommand.plan: PlanEditCommand | None` (chỉ với `approve`); quyết định vẫn qua route approval hiện có (đúng
  người duyệt, `expected_version`, digest, hết hạn).
- `ApprovalView.kind = "plan"` + `plan: PlanApprovalView`.
- `AgentThreadSummary.plan_step: {step_id, number, title} | None` (thẻ giao việc trỏ bước).
- Route mới có dòng trong `tests/route_authorization.py`; contract sinh lại (`api.export_contracts`, `gen:types`).

## 8. Web

- **Thẻ kế hoạch** (`PlanCard`, hội thoại chính, dưới khối hoạt động của yêu cầu; cả run con có kế hoạch): tiêu đề, phạm
  vi, các bước đánh số với tên agent ("A01 tự làm" khi null), kết quả mong đợi, giả định, câu hỏi mở, diff khi là bản
  sửa đổi. Người duyệt: **Duyệt kế hoạch / Sửa kế hoạch / Từ chối kèm lý do** (sửa: tiêu đề, phạm vi, tên bước, agent
  chọn trong `allowed_agents`, kết quả mong đợi, thêm/bỏ/đưa lên bước, giả định, câu hỏi mở → "Lưu và duyệt"; từ chối
  bắt buộc lý do → `revise`). Người khác: "Chờ {người duyệt} duyệt". Sau quyết định: chỉ xem, trạng thái từng bước, "Duyệt
  bởi {người} (đã sửa)". ApprovalPanel hiện phiếu `plan` chỉ xem (duyệt / yêu cầu lập lại / từ chối như mọi phiếu).
- **Bảng Tiến độ**: run gốc có kế hoạch đã duyệt → danh sách bước có số thứ tự, tên, agent, nhãn trạng thái (chưa làm /
  đang làm / xong / một phần / lỗi), meta "x/y bước"; không có kế hoạch hoặc chưa duyệt → các giai đoạn như cũ.
- **Thẻ giao việc** (Spec 037/040): nhãn "Bước n: {tên bước}".
- Cập nhật sống: đọc lại kế hoạch khi bất kỳ run nào trong cây đổi trạng thái/phiên bản (runs từ SSE `Last-Event-ID` +
  polling dự phòng); sau quyết định FE theo dõi run như sau khi duyệt ở ApprovalPanel (`followDecision`).
- i18n vi/en: `plan.*`, `approval.kind.plan`.

## 9. Template

```yaml
planning:
  mode: required          # required | optional | off (không khai = off)
  min_steps: 2            # 1..12: từ bao nhiêu việc (giao việc + effect) thì cần kế hoạch
  max_revisions: 3        # 1..10: số lần người duyệt được yêu cầu lập lại
  explore_before_plan: true
```

Chỉ là cấu hình; pin trong snapshot của run (`AgentConfig.planning`, không khai thì không ghi → digest/config_version
agent cũ không đổi). `green_sm_fleet`: A01 `required`, `min_steps: 2`, thêm đoạn instruction "Kế hoạch trước khi làm"
(không có mã kịch bản); A02–A05 không bật. Hướng dẫn: [template guide §4.3b](../guides/template-guide.md).

## 10. Kiểm chứng

- Unit `tests/unit/test_plan_and_execute.py` (23): kiểm kế hoạch (trùng id, rỗng, quá 12 bước, agent không hợp lệ), diff
  cấu trúc/câu chữ, gắn bước (tường minh, tự gắn, ngoài kế hoạch), trạng thái bước (giao lại sau lỗi, một phần, bước tự
  làm, run lỗi), ngưỡng cổng; luồng graph: chờ duyệt không giao việc, duyệt → giao theo bước + context có kế hoạch và
  trạng thái, sửa rồi duyệt (bản sửa được dùng), từ chối kèm lý do → revision mới + giới hạn, từ chối → dừng, `required`
  chặn rồi lập kế hoạch, câu hỏi một miền không có kế hoạch, agent bỏ qua yêu cầu → `plan_required`, giao ngoài kế hoạch
  → bản sửa đổi phải duyệt lại (diff), sửa câu chữ áp dụng ngay, duyệt kế hoạch = xác nhận cổng điều tra, giao lại sau lỗi
  trong cùng bước, agent không bật planning không đổi, revision cũ bị từ chối; cấu hình Template (giá trị sai, `off`,
  snapshot). `test_model_port.py` (envelope + chỉ dẫn chỉ khi bật), `test_green_sm_template.py` (A01 bật, A02–A05
  không), `test_run_activity.py`, `test_api_v1_routes.py`.
- Integration `tests/integration/test_plan_and_execute_flow.py` (PostgreSQL, runner thật, model scripted): đề xuất → API
  kế hoạch/approval `plan`/message → bản sửa sai bị 422 → sửa rồi duyệt → chỉ bước còn lại được giao → tiến độ `done`,
  `thread_ids`, quyết định của ai, `plan_step` trên trao đổi, audit `plan.edited`/`plan.proposed`/`plan.approved`; từ chối
  kèm lý do → revision 2 → từ chối → dừng không giao việc; agent không bật planning không đổi (404 kế hoạch).
- Web: `PlanCard.test.tsx` (thẻ chờ duyệt, duyệt gửi đúng revision/version, sửa rồi duyệt, từ chối cần lý do → `revise`,
  người không duyệt chỉ xem, thẻ đã duyệt; bảng Tiến độ theo kế hoạch gồm một phần/lỗi; không kế hoạch giữ giai đoạn cũ;
  thẻ giao việc có bước), `ConversationView.test.tsx` (thẻ trong hội thoại, bong bóng chỉ dòng đầu; không kế hoạch thì
  không gọi API).
- Model scripted và dữ liệu tổng hợp; không phải bằng chứng chất lượng kế hoạch của model thật.

## Câu hỏi mở

- Q42.1: chỉ requester duyệt kế hoạch (như mọi proposal). Có cần cho role khác (ví dụ người giám sát của agent) duyệt hoặc
  được xem thẻ kế hoạch không?
- Q42.2: bản sửa đổi chỉ đổi câu chữ được áp dụng không cần duyệt lại. Giữ, hay mọi bản sửa đổi đều phải duyệt lại?
- Q42.3: bước giao cho người (human task) chưa có trong kế hoạch (agent nhận của bước chỉ là agent). Có cần không?
- Q42.4: trạng thái bước agent tự làm suy ra theo thứ tự. Có cần tín hiệu tường minh từ model (ví dụ "bước 3 xong") không?
- Q42.5: thẻ kế hoạch nên thu gọn sau khi run xong (chỉ còn tiêu đề + x/y bước) hay giữ mở như hiện tại?
- Q42.6: `min_steps: 2` cho A01 — sau khi quan sát run thật có cần đổi ngưỡng không (ví dụ 1 để mọi câu hỏi giao việc đều có
  kế hoạch)?
