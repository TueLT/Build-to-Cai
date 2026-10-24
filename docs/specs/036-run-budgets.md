# SPEC 036 — Ngân sách run: model thấy ngân sách, kết thúc mềm, token và thời gian, trần theo số liệu

- Trạng thái: **Draft (đã cài đặt, chờ Project Lead duyệt)**.
- Nhánh: chưa tạo.
- Quyết định nền: ADR 007 (thông số vận hành từ env, có validate), [Spec 015](015-unified-agent-graph.md) §2 (budget cả
  cây run), [Spec 019](019-moderated-debate.md) (tranh luận dừng khi hết budget), [Spec 025](025-run-activity-timeline.md)
  (dòng hoạt động "7/48 bước"), [Spec 033](033-org-model-settings.md) (org hạ trần trên trang Cài đặt),
  [run-config-pinning](../implementation/run-config-pinning.md) (run pin snapshot).
- Quyết định của Project Lead áp vào spec này: chi tiết debug (prompt, input/output model, args/kết quả tool) nằm ở
  LangSmith (Spec 038, song song); bảng/cột mới của spec này chỉ lưu **con số** cần cho ngân sách và gợi ý trần.

## Vấn đề

Trước spec này, ngân sách run chỉ là bộ đếm lượt model: `CAI_RUN_MAX_MODEL_STEPS=16` mỗi run và
`CAI_RUN_TREE_MAX_MODEL_STEPS=48` mỗi cây run.

1. Hai số 16/48 đặt khi chưa có số liệu.
2. Chạm trần là dừng cứng: `tree_budget_exceeded` đánh `failed` cả cây, phần việc các run con đã làm không tới người dùng.
3. Lượt model không phản ánh chi phí: một lượt có thể vài trăm hoặc 16k token; token và thời gian chạy đo đúng hơn.
4. Agent không thấy ngân sách nên không lập kế hoạch được ("còn 4 lượt → tổng hợp ngay").

## Mục tiêu

1. Mỗi lượt model thấy một dòng ngân sách do platform sinh: còn bao nhiêu lượt (run, cây), token (run, cây) và thời gian.
2. Hết ngân sách thì **kết thúc mềm**: một lượt cuối không tool để agent trả kết quả tốt nhất từ phần đã có; run kết
   thúc `succeeded` với kết quả một phần và mã lý do ổn định. Run con trả phần đã có cho run cha như kết quả thường; run
   gốc luôn còn phần dự trữ để tổng hợp.
3. Thêm ngân sách token và thời gian chạy cạnh lượt model; env là mặc định và trần, org hạ được trên trang Cài đặt,
   Template hạ được theo agent.
4. Đặt trần theo số liệu: usage từng run và từng cây được lưu bền; lệnh báo cáo in p50/p95/max và trần gợi ý.
5. Loop guard: agent lặp lại đúng lời gọi tool lỗi thì được nhắc, lặp nữa thì vào lượt cuối.

## Ngoài phạm vi

- Quy đổi chi phí tiền theo model/giá provider; token cache được tính như token thường (Q36.8).
- Tự động đổi trần theo báo cáo: lệnh chỉ đọc và gợi ý, operator tự đặt env/thiết lập org/`budget` Template.
- Ngân sách theo người dùng, theo ngày hoặc theo org (quota).
- Đổi cơ chế các lượt đánh giá/tổng hợp của moderator tranh luận (Spec 019) — xem §3.6.
- Lưu nội dung để debug (prompt, output model, args/kết quả tool): thuộc Spec 038.

## 1. Mô hình ngân sách

| Ngân sách | Env (mặc định) | Org (trang Cài đặt) | Template (`budget` của agent) |
| --- | --- | --- | --- |
| Lượt model một run | `CAI_RUN_MAX_MODEL_STEPS` (16) | `max_model_steps` | `max_model_steps` |
| Lượt model cả cây | `CAI_RUN_TREE_MAX_MODEL_STEPS` (48) | `tree_max_model_steps` | — |
| Token một run (vào + ra) | `CAI_RUN_MAX_TOKENS` (400000) | `max_tokens` | `max_tokens` |
| Token cả cây (vào + ra) | `CAI_RUN_TREE_MAX_TOKENS` (1200000) | `tree_max_tokens` | — |
| Thời gian chạy cả cây (giây) | `CAI_RUN_TREE_MAX_SECONDS` (900) | `tree_max_seconds` | — |
| Dự trữ cho run gốc | `CAI_RUN_TREE_RESERVE_STEPS` (2), `CAI_RUN_TREE_RESERVE_TOKENS` (50000) | — | — |

- **Giá trị hiệu lực = min(env, org)**; org chỉ hạ, không nâng. Budget cây hiệu lực không nhỏ hơn budget một run hiệu lực
  (lượt và token, như Spec 015 §2): budget một run bị hạ theo cây. Từ [Spec 170 §13](170-agent-computer-sessions-and-tools.md),
  `budget` của agent trong Template thay trần một run của agent đó (nâng hoặc hạ) tới trần platform
  `CAI_AGENT_MAX_MODEL_STEPS_CEILING` / `CAI_AGENT_MAX_TOKENS_CEILING`; agent có tool `browser`/`computer` không khai
  `budget` dùng trần máy tính; cây nới theo agent rộng nhất của Template đã pin.
- Validate (ADR 007, `runtime_config.py`): số nguyên dương; cây ≥ một run; dự trữ là số nguyên không âm và nhỏ hơn trần
  cây tương ứng. Sai thì API và worker không khởi động.
- Giá trị mặc định token/thời gian là **điểm xuất phát bảo thủ khi chưa có số liệu** (khoảng 3 lần một run nặng ở môi
  trường local; trần thời gian không tính lúc chờ người). Operator thay bằng số gợi ý của báo cáo (§6). Q36.1.
- Dự trữ áp lên trần cây đã hạ nhưng không vượt nửa trần (org hạ trần cây xuống 3 thì run con vẫn còn 2 lượt).

## 2. Dòng ngân sách trong context

Trước mỗi lượt model, harness ghi `ModelContext.budget`: một câu tiếng Việt do platform sinh (catalog thông báo
`budget.*`), không lấy câu chữ từ Template. Chỉ liệt kê ngân sách có cấu hình. Ví dụ:

> Ngân sách còn lại (platform tính): run này còn 12/16 lượt model sau lượt này; cả yêu cầu còn 37/46 lượt; run này còn
> ~348000/400000 token; cả yêu cầu còn ~1010000/1150000 token; còn ~824/900 giây chạy.

- Run con thấy trần cây đã trừ phần dự trữ (46 thay vì 48); run gốc thấy trần đầy đủ.
- Phần còn lại ≤ 25% hoặc ≤ 2 lượt: thêm "Sắp hết ngân sách: ưu tiên tổng hợp và trả kết quả sớm."
- Lượt cuối: thêm "ĐÂY LÀ LƯỢT CUỐI (<lý do>). Không gọi tool, không giao việc, không hỏi thêm…".
- OpenAI port gửi `budget` trong JSON context và một câu trong instructions nói `budget` là ngân sách do platform tính.

## 3. Kết thúc mềm

### 3.1 Quyết định trước mỗi lượt

`harness/runtime/budget.py` (`plan_run`, `plan_tree`) và `_Meter` trong `graphs.py`:

1. Ngân sách run (không side effect): đã dùng hết lượt → **dừng**; lượt sắp gọi là lượt cuối được phép → **lượt cuối**;
   token còn lại ≤ 0 hoặc nhỏ hơn token của lượt trước → **lượt cuối** (`run_tokens`).
2. Ngân sách cây: ghi nguyên tử một lượt nếu cây còn dưới trần (run con: trần trừ dự trữ). Cây từ chối → **dừng**; lượt
   vừa ghi chạm trần → **lượt cuối** (`tree_steps`); token cây hoặc thời gian còn lại ≤ 0 hoặc nhỏ hơn chi phí lượt trước
   → **lượt cuối** (`tree_tokens`, `tree_time`).

Token và thời gian không đoán trước được, nên lượt cuối kích hoạt khi phần còn lại nhỏ hơn chi phí lượt trước (context chỉ
lớn dần) hoặc đã hết. Lượt cuối có thể vượt trần một lượt: đây là trần mềm, đúng như các framework tham chiếu.

### 3.2 Lượt cuối không tool (phase `finalize`)

- Context có `phase = finalize` và dòng ngân sách đánh dấu lượt cuối. OpenAI port dùng schema chỉ có `outcome_kind=final`
  (`_FinalDecision`), không mở sandbox, không có tool hosted; `PHASE_GUIDE["finalize"]` yêu cầu trả kết quả tốt nhất từ
  dữ liệu đã có, chỉ cite source có trong input, ghi phần thiếu/chưa xác minh vào `report.limitations`.
- Outcome `final` → node `complete` như thường; run `succeeded`, `result.partial = {reason, budget, finished_by: "model"}`
  và report có thêm limitation "Dừng sớm vì <lý do> — đây là kết quả một phần." (nên message trong hội thoại cũng có).
- Không còn lượt để sửa: claim trỏ nguồn không có bị **bỏ** khỏi report kèm limitation liệt kê vi phạm; luật evidence
  `block` hạ thành limitation (như nhánh degrade sẵn có). Không có lượt `repair`.

### 3.3 Platform tự tổng hợp (backstop)

Khi không được gọi model (cây từ chối lượt, run đã dùng lượt cuối mà graph còn xin lượt) hoặc lượt cuối không dùng được
(model port lỗi, outcome khác `final`), platform lập `final` tất định, không gọi model: lý do dừng sớm + summary của các
nhánh con + số kết quả tool/nguồn đã có. `finished_by = "platform"`. Evidence thô của run (tool/metrics/knowledge) vẫn
nằm trong state và đi theo kết quả về run cha. Dừng cứng (`failed`) chỉ còn khi chính bước của graph lỗi (`execution_failed`
như trước), không vì ngân sách.

### 3.4 Mã lý do

`PartialResult` (`harness/runtime/types.py`, view `RunPartialView`):

| `reason` | `budget` | Khi nào |
| --- | --- | --- |
| `budget_exhausted` | `run_steps` / `tree_steps` / `run_tokens` / `tree_tokens` / `tree_time` | Ngân sách tương ứng hết |
| `repeated_tool_error` | — | Loop guard (§5) |
| `model_output_invalid` | — | Output sai contract sau lần cho sửa (§3.7) |

`finished_by`: `model` (lượt cuối do agent viết) hoặc `platform` (§3.3). Run vẫn `succeeded`; `failure` để trống.

### 3.5 Run con và run cha; dự trữ cho run gốc

- `ChildResult.partial` (field mới, mặc định None; kết quả con ghi trước spec đọc được như cũ): run con dừng sớm trả
  summary, citation, evidence thô như kết quả thường, kèm lý do. Run cha làm tiếp (không chờ, không fail).
- Không còn đường "hết budget cây → đánh `failed` mọi run còn mở" (`_stop_tree` chỉ còn cho checkpoint cũ còn mã lỗi cũ).
  Nhánh song song không còn lượt sẽ kết thúc bằng §3.3 ở lượt kế tiếp của chính nó; nhánh đang chờ người vẫn chờ, khi
  được trả lời thì kết thúc như vậy.
- Dự trữ: run con chỉ ghi được lượt/token tới trần trừ dự trữ; run gốc dùng tới trần đầy đủ nên luôn còn ít nhất phần dự
  trữ để tổng hợp kết quả con (trừ khi chính run gốc đã tiêu hết).

### 3.6 Tranh luận (Spec 019)

- Bên tranh luận là run con: hết ngân sách thì trả kết quả một phần như §3.5. Vòng có bên dừng vì ngân sách **cây** →
  tranh luận kết thúc với `end_reason = tree_budget` như trước (platform tổng hợp phần đã có); kết quả run moderator mang
  `partial`.
- Lượt `debate_assess`/`debate_summarize` của moderator **giữ cơ chế cũ** (không có lượt `finalize`): hết ngân sách trả
  failure cũ nội bộ để tranh luận tự kết thúc với phần đã có; token/thời gian sắp hết cũng coi là hết. Q36.3.

### 3.7 Output model sai contract

Giữ "cho sửa đúng một lần" (tính vào ngân sách). Vẫn sai → lượt cuối không tool với `reason = model_output_invalid`; lượt
cuối cũng sai (hoặc không còn lượt) → platform tự tổng hợp (§3.3). Run con mang theo dữ liệu đã thu (vd số liệu đã xuất)
về run cha thay vì `failed` với `model_output_invalid` như trước.

## 4. Token và thời gian chạy

- **Token**: usage do Responses API trả (`input_tokens` + `output_tokens`) của mọi request provider trong một lượt (kể cả
  lần gọi lại sau khi sandbox hết hạn). Model port báo qua contextvar (`harness.runtime.budget.report_usage`), giống cách
  stream câu trả lời/tóm tắt suy nghĩ đi ra port, nên các lớp bọc ModelPort không đổi chữ ký. Model scripted (E2E/test)
  khai `usage` theo rule. Token của run giữ trong state (ngân sách run); token cây ghi bền (§6).
- **Thời gian chạy của cây** = hợp các khoảng worker chạy graph của một run trong cây (`Coordinator._advance` →
  `TreeBudgetPort.segment`). Lúc run chờ người (approval, hỏi requester, human task, quyền) không có khoảng nào mở nên
  **không tính**; lúc nằm trong hàng chờ worker cũng không tính. Nhánh song song chồng nhau chỉ tính một lần (đếm khoảng
  đang mở `active_count`, mốc `active_since` theo đồng hồ DB). Worker chết giữa khoảng thì khoảng còn mở và thời gian tiếp
  tục tăng — đếm dư, không đếm thiếu, như bộ đếm lượt (Q36.5).
- Chưa có trần thời gian cho một run riêng (Q36.4).

## 5. Loop guard

Theo dõi chuỗi lời gọi tool **lỗi** liên tiếp giống hệt nhau (tool + đối số + lỗi; không tính `call_id`):

1. Lần lặp thứ nhất (lời gọi thứ 2): kết quả tool có thêm limitation của platform: lời gọi lặp lại đúng lời gọi lỗi trước,
   đổi cách làm hoặc trả kết quả.
2. Lần lặp thứ hai (lời gọi thứ 3): lượt model kế tiếp là lượt cuối với `reason = repeated_tool_error`.

Lời gọi khác (đối số/tool/lỗi khác) hoặc thành công thì đếm lại. Áp cho tool connector và built-in (`read_file`,
`read_metrics`, `retrieve_evidence`) khi kết quả `status = error`. Tất định, không dùng model.

## 6. Ghi usage và báo cáo

### 6.1 Lưu trữ (migration 0030)

- `run_tree_budgets` thêm `input_tokens`, `output_tokens`, `active_ms`, `active_since`, `active_count`.
- Bảng mới `run_usage` (một dòng mỗi run): `run_id`, `org_id`, `root_run_id`, `agent_id`, `model_steps`, `input_tokens`,
  `output_tokens`, `active_ms`, thời điểm tạo/sửa.
- `org_model_settings` thêm `max_tokens`, `tree_max_tokens`, `tree_max_seconds`.
- Kết quả (succeeded/failed, `partial` và lý do) đọc ở `runs`; Template version đọc ở snapshot đã pin
  (`run_config_snapshots`). Bảng/cột mới chỉ có con số và ID — **không** lưu prompt, input/output model, args/kết quả tool
  (quyết định của Project Lead; chi tiết debug ở LangSmith, Spec 038). Run/cây tạo trước migration không có số liệu, không
  backfill.

### 6.2 Lệnh báo cáo

```
npm run usage:report -- --org <org_id> [--since YYYY-MM-DD] [--json]
```

(`backend/task_services/usage_report.py`, cần `CAI_DATABASE_URL` trong `.env`, chỉ đọc). In theo agent (mỗi run) và theo
cây: số run đã kết thúc, p50/p95/max của lượt, token, thời gian chạy; số run hết ngân sách, số run kết quả một phần, số run
`failed`, lý do kết quả một phần; trần gợi ý cho từng agent (dùng cho Template `budget`) và cho env.

- Phân vị theo nearest-rank (giá trị quan sát được).
- **Trần gợi ý = max(⌈1,5 × p95⌉, max của các run thành công đầy đủ)**: không bao giờ thấp hơn mức một run thành công đã
  cần. Run chạm trần là số liệu bị cắt (nhu cầu thật có thể lớn hơn); nhiều run chạm trần thì nâng trần rồi đo lại.

Ví dụ (dữ liệu tổng hợp của test integration, model scripted báo 1000/100 token mỗi lượt):

```
Usage report — org org-sample, từ 1970-01-01: 7 run đã kết thúc, 3 cây

Theo agent (một run)
agent                         runs  steps p50/p95/max         tokens p50/p95/max     giây p50/p95/max hết NS 1 phần failed gợi ý steps gợi ý tokens
policy-reader                    1              1/1/1                      0/0/0          0.3/0.3/0.3      0      0      0           2            0
sample-orchestrator              3              2/2/2             1100/2200/2200          0.6/0.7/0.7      1      1      0           3         3300
stock-analyst                    3              2/3/3             2200/2200/2200          0.7/0.7/0.7      2      2      0           5         3300
(mọi agent)                      7              2/3/3             1100/2200/2200          0.6/0.7/0.7      3      3      0           5         3300

Theo cây (run gốc + mọi run được giao việc)
cây                              3              4/6/6             3300/4400/4400          1.4/1.7/1.7      1      1      0           9         6600

Lý do kết quả một phần (run): tree_steps=3
...
  CAI_RUN_TREE_MAX_MODEL_STEPS=9
```

## 7. Budget của agent trong Template

```yaml
# templates/<name>/agents/<agent>.yaml
budget:
  max_model_steps: 8      # tùy chọn
  max_tokens: 150000      # tùy chọn (token vào + ra của một run của agent này)
```

- Chỉ cấu hình, không logic. Cần ít nhất một field; mỗi field ≥ 1 và không vượt trần platform
  (`CAI_AGENT_MAX_MODEL_STEPS_CEILING`, `CAI_AGENT_MAX_TOKENS_CEILING`; Spec 170 §13) khi validate/seed — lỗi chỉ đúng
  `agents/<id>.yaml: budget.<field>` (tiền lệ `CAI_DEBATE_MAX_ROUNDS`, Q36.6). Lúc chạy lấy min với trần platform hiện hành.
- `AgentConfig.budget` pin trong snapshot của run; không khai thì không ghi (Template và snapshot cũ giữ nguyên digest).

## 8. Pin cấu hình và tương thích

- `RuntimeSnapshot` thêm `max_tokens`, `tree_max_tokens`, `tree_max_seconds`, **chỉ ghi khi khác env** (như Spec 033);
  thiếu = env của worker. Run con dùng snapshot của run cha nên cả cây cùng trần.
- Không đổi cấu trúc graph (không node mới): lượt cuối và platform tổng hợp chạy trong node model sẵn có, nên
  `GRAPH_VERSION` giữ nguyên 3 và checkpoint đang chạy resume được. Key state mới (`model_tokens`, `last_step_tokens`,
  `last_step_seconds`, `finishing`, `partial`, `force_finish`, `tool_error_streak`) thiếu thì coi như 0/None.
- Approval/wait, delegation, `step_approval`, effect giữ nguyên ngữ nghĩa: lượt cuối chỉ thay một lượt model; không tạo
  proposal, không giao việc, không hỏi thêm.
- `loop_budget_exceeded`/`tree_budget_exceeded` không còn là kết quả của run thường (chỉ còn nội bộ lượt moderator tranh
  luận và checkpoint cũ).

## 9. API và web

- `RunView.partial` (`RunPartialView`: `reason`, `budget`, `finished_by`), chỉ khi run `succeeded`.
- `ModelSettingsView`/`ModelSettingsRevisionView`/`UpdateModelSettingsCommand`: thêm `max_tokens`, `tree_max_tokens`,
  `tree_max_seconds` (+ `effective_*`, `*_ceiling`); PUT trả 422 `invalid_configuration` khi vượt env hoặc token cây nhỏ
  hơn token một run. Không thêm route.
- Event `run.step_started` và `RunActivityItemView`: thêm `tree_tokens_used` (token cả cây trước bước) và
  `tree_token_budget`.
- Dòng thu gọn của timeline: "… · 6/48 bước · 123k/1.2M token" (cả khi run đã xong). Run gốc kết quả một phần có nhãn
  "Dừng sớm do hết ngân sách bước/token/thời gian — kết quả một phần" (thêm "(platform tổng hợp)" khi `finished_by =
  platform`); việc giao cho run con dừng sớm có nhãn tương tự.
- Trang Cài đặt → Model: nhóm "Ngân sách mỗi yêu cầu" thêm ba ô token một run, token mỗi cây, thời gian chạy của cây; kiểm
  1..trần và token cây ≥ token một run ngay khi nhập; lịch sử hiện thêm ba giá trị.

## 10. Chuẩn ngành và chỗ khác

| Mẫu | Tham chiếu | Ở cAI |
| --- | --- | --- |
| Model thấy ngân sách | LangGraph `RemainingSteps`; Anthropic context-awareness (token budget trong context) | Dòng ngân sách máy sinh ở mọi lượt, gồm lượt, token, thời gian của run và cây |
| Kết thúc mềm | LangGraph `create_react_agent` trả message cuối khi `remaining_steps` thấp; Claude Agent SDK `error_max_turns` kèm output một phần | Lượt `finalize` không tool + platform tổng hợp khi lượt cuối không dùng được; run `succeeded` + `partial` |
| Ngân sách token/thời gian | Trần token/time của agent SDK | Trần mềm theo dự báo chi phí lượt trước; thời gian loại trừ lúc chờ người |

Khác biệt có chủ ý:

- Không tạo trạng thái run mới (`partial`) mà dùng `succeeded` + `partial`: task, hàng chờ, routine, FE đang dựa trên tập
  trạng thái hiện có (Q36.2).
- Không dừng giữa một lượt model khi vượt token/thời gian (không hủy request provider); quyết định trước mỗi lượt.
- Dự trữ riêng cho run gốc (không thấy ở framework một agent) vì cAI có cây run nhiều cấp.

## Kiểm chứng

- Unit: `tests/unit/test_run_budgets.py` (dòng ngân sách; lượt cuối cho `run_steps`/`run_tokens`/`tree_steps`/
  `tree_tokens`/`tree_time`; platform tổng hợp; bỏ claim chưa xác minh ở lượt cuối; run con output sai trả kết quả một phần
  về run cha; dự trữ; thời gian không tính lúc chờ người; khoảng chồng nhau; loop guard; min(env, org, Template); Template
  `budget`; OpenAI port lượt cuối + usage; báo cáo; env), cập nhật `test_unified_graph.py`, `test_debate.py`,
  `test_assignment_runtime.py`, `test_model_output_repair.py`.
- Integration (PostgreSQL): `tests/integration/test_run_budgets_flow.py` (cây hết budget: run con kết quả một phần, run
  gốc trả lời bằng dự trữ; hết hẳn: platform tổng hợp, message có "kết quả một phần", `RunView.partial`; usage bền và báo
  cáo), `test_model_settings.py` (token/thời gian validate + pin), `test_debate_flow.py`, `test_migrations.py`.
- Web: `RunTimeline.test.tsx` (token trong dòng thu gọn, nhãn kết quả một phần), `SettingsView.test.tsx` (ba ô mới).

## Câu hỏi mở

- Q36.1: Giá trị mặc định `CAI_RUN_MAX_TOKENS=400000`, `CAI_RUN_TREE_MAX_TOKENS=1200000`, `CAI_RUN_TREE_MAX_SECONDS=900`,
  dự trữ 2 lượt / 50000 token chọn khi chưa có số liệu. Giữ làm điểm xuất phát hay đặt khác trước khi có báo cáo?
- Q36.2: Kết quả một phần là `succeeded` + `partial` (không thêm trạng thái run). Có cần trạng thái riêng cho task/routine
  (vd routine alert ghi "một phần") không?
- Q36.3: Lượt đánh giá/tổng hợp của moderator tranh luận giữ cơ chế dừng cũ (tranh luận tự kết thúc với phần đã có). Có
  cần lượt `finalize` cho moderator không?
- Q36.4: Có cần trần thời gian cho một run riêng (ngoài trần cả cây) không?
- Q36.5: Worker chết giữa một khoảng chạy làm thời gian của cây tiếp tục tăng (đếm dư). Có cần đóng khoảng khi reclaim
  lease không?
- Q36.6: `budget` của Template validate theo trần env lúc seed; hạ env sau đó làm Template cũ không seed lại được (lúc chạy
  vẫn min). Giữ như tiền lệ `CAI_DEBATE_MAX_ROUNDS` hay chỉ cảnh báo?
- Q36.7: Org có cần chỉnh phần dự trữ cho run gốc trên trang Cài đặt không (hiện chỉ env)?
- Q36.8: Token cache (`input_tokens` gồm phần cached) tính đủ vào ngân sách. Có cần tính riêng/giảm trọng số không?
