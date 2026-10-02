# SPEC 043 — Function calling gốc: mỗi tool và hành động là một function strict, tool gọi song song trong một lượt

- Trạng thái: **Draft (đã cài đặt sau công tắc `CAI_MODEL_PROTOCOL`, mặc định `native` từ khi có
  [Spec 046](046-append-only-model-input.md); `decision` vẫn chọn được; chờ Project Lead duyệt)**.
- Nhánh: chưa tạo.
- Quyết định nền: [Spec 004](004-api-events.md) §4 (`outcome_kind`, contract Runtime ↔ Coordination), [Spec 012](012-mcp-m1.md)
  (gate `tool.execute`, `input_schema` đã pin), [Spec 015](015-unified-agent-graph.md) (graph hợp nhất, `GRAPH_VERSION`),
  [Spec 019](019-moderated-debate.md) (tranh luận), [Spec 021](021-real-answer-streaming.md) (stream câu trả lời),
  [Spec 022](022-mcp-write-tools-and-connector-limits.md) (tool ghi qua effect), [Spec 024](024-agent-code-sandbox.md)
  (sandbox), [Spec 025](025-run-activity-timeline.md) (dòng hoạt động), [Spec 036](036-run-budgets.md) (ngân sách, lượt
  cuối, loop guard), [Spec 038](038-langsmith-tracing.md) (tracing), [Spec 039](039-tool-catalog-agent-scopes.md) (danh
  mục tool theo agent), [Spec 041](041-context-efficiency.md) (lược kết quả tool, prefix ổn định), ADR 007 (thông số từ
  env, có validate), [audit harness 01/10](../reviews/harness-audit-2026-10-01.md) (A5, C-2),
  [Spec 042](042-plan-and-execute.md) (`plan_proposal`, `plan_step_id`), [Spec 045](045-pause-and-redirect.md) (tạm dừng),
  [Spec 046](046-append-only-model-input.md) (input chỉ nối thêm — thay §4 cũ).
- Không đổi: quyền của run = requester ∩ agent ∩ task; quyền dùng tool = `agent.execute` + binding; chỉ con người duyệt;
  luật history (AGENTS.md). Hai protocol ra **cùng outcome nội bộ**, nên graph, kiểm quyền, phiếu duyệt, ngân sách, luật
  evidence, dòng hoạt động và tracing chạy như nhau.

## Vấn đề

`harness/runtime/openai_model.py` (protocol hiện tại, gọi là `decision`) gọi Responses API một lần mỗi lượt với
`text_format=_Decision`: model phải trả **một** envelope JSON phẳng (`outcome_kind` + ~25 field nullable; tool connector
là `tool_id` + `tool_args_json` dạng chuỗi). Tool native duy nhất là `code_interpreter` (hosted). Ca thật trên GSM:

| Triệu chứng | Nguyên nhân trong envelope |
| --- | --- |
| Args sai: `{"view": null}`, `{}`, object ở chỗ cần chuỗi JSON | `tool_args_json` là chuỗi: constrained decoding không biết schema của tool |
| `tool_call` với `tool_id: null` → `model_output_invalid` (audit A5, `run_f7b4…`) | Mọi field nullable; schema không ràng buộc field nào đi với `outcome_kind` nào |
| Chạy code giữ chỗ (`print("noop")`, `# no-op private`) | `code_interpreter` là tool native duy nhất trong request |
| `failure` tự bịa `TOOL_RESULT_NOT_AVAILABLE` ("chưa nhận kết quả tool") | Kết quả tool là một mảng trong context JSON, không gắn với lời gọi; `failure` mở cho mọi lượt, mã tự do |
| Một tool mỗi lượt | Envelope chỉ chứa một hành động |
| ~12,4k ký tự schema `_Decision` gửi lại mỗi lượt (14% input, Spec 041 §Đo) | Schema cố định cho mọi agent, kể cả field agent không dùng |
| `code_interpreter` xuất hiện giữa run làm mất prompt cache (Q41.6) | Chỉ gắn khi sandbox có file |

## Mục tiêu

1. Công tắc `CAI_MODEL_PROTOCOL=native|decision` (ADR 007), **pin theo run** trong snapshot: run không đổi protocol giữa
   chừng. Mặc định `native` (Q43.1, §8).
2. Protocol `native`: mỗi tool/hành động điều khiển là một **function strict** (constrained decoding đảm bảo args đúng
   schema); function sinh từ model outcome nội bộ qua **registry**, outcome kind mới tự có function.
3. Một response được gọi **nhiều tool song song**; hành động điều khiển phải đứng **một mình**. Mỗi lời gọi vẫn qua gate
   như cũ; kết quả trả lại model là `function_call_output` đúng `call_id`.
4. Không gửi schema `_Decision` ở protocol native; danh sách tool ổn định trong run (prompt cache); sandbox gắn suốt run.
5. Model scripted chạy được hai protocol; integration chứng minh cùng kết quả.

## Ngoài phạm vi

- Bỏ protocol `decision`; provider khác OpenAI (thiết kế giữ trung lập, §9).
- Reasoning item và cách dựng input giữa các lượt: thuộc [Spec 046](046-append-only-model-input.md).
- Đổi FE: dòng hoạt động đã có một dòng mỗi lời gọi tool; bước có lời gọi song song vẫn là một bước `tool_call`.

## 1. Protocol và pin theo run

- `runtime_config.model_protocol()` đọc `CAI_MODEL_PROTOCOL` (`native` | `decision`, không phân biệt hoa thường; trống =
  `native`; giá trị khác → worker không khởi động). `RunnerSettings.model_protocol` (mặc định `native`).
- Run mới: `RuntimeSnapshot.capture(model_protocol=…)` ghi `model_protocol: native` vào snapshot; `decision` **không ghi**
  (thiếu = `decision`), nên snapshot/digest của run cũ và run decision không đổi. Run con thừa kế snapshot của cha
  (`PgPinnedRunStore`) nên cả cây cùng protocol.
- Worker dựng port theo snapshot (`snapshot.model_protocol or "decision"`), không theo env hiện hành: đổi env khi run đang
  chạy chỉ áp cho run mới.
- `OpenAIModelPort(protocol=…)`, `ScriptedModelPort(protocol=…)`; port không biết protocol khác → `ValueError`.

## 2. Danh mục function (`harness/runtime/native_protocol.py`)

### 2.1. Thành phần và thứ tự (ổn định trong run)

`build_catalog(context, effective_tools(config))`:

1. **Built-in được bind** (theo `effective_tools`, như kiểm `tool_not_available` của graph): `read_metrics`,
   `retrieve_evidence`, `read_file`.
2. **Tool connector**: một function mỗi `ToolOption` trong `context.tools` (đã lọc theo binding + quyền, Spec 039), xếp
   theo `tool_id`; tên = `tool_id` (trùng tên function của platform → `tool_<id>`); mô tả = mô tả do server khai (dữ liệu
   không tin cậy, instructions nói rõ). `input_schema` đã pin → schema strict (§2.3).
3. **Hành động điều khiển** có trong context của agent:

| Function | Có khi | Bước được gọi | Outcome nội bộ |
| --- | --- | --- | --- |
| `delegate(assignments[{delegation_key, target_agent_id, objective, input_refs, plan_step_id}])` | `delegates` hoặc member `task_candidate` | thường | `delegate` (`allowed_scope_ref` do Coordination dẫn xuất, model không khai; `plan_step_id` của Spec 042, null khi không có kế hoạch) |
| `ask_requester(question)` | luôn | thường | `human_request` `input` |
| `request_access(reason)` | luôn | thường | `human_request` `access` (lý do không vào outcome, như protocol decision) |
| `propose_effect(proposal, report)` | `effects` | thường | `human_request` `approval` + `ProposalDraft` |
| `request_step_approval(description, reason, delegate{assignments} \| null)` | luôn | thường | `step_approval` (action = giao việc, hoặc null = bước chỉ mô tả bằng lời; xin duyệt gọi tool đọc bị bỏ — AB-04) |
| `propose_plan(title, scope, steps[{step_id, title, agent_ref, expected_output}], assumptions, open_questions)` | agent có `planning` (Spec 042) | thường | `plan_proposal` |
| `open_debate(question)` | moderator | thường, khi chưa mở | `open_debate` |
| `assess_debate(consensus, agreed_points, open_points)` | moderator | `debate_assess` | `debate_assessment` |
| `summarize_debate(agreed_points, disputed_points, recommendation, conclusion, limitations)` | moderator | `debate_summarize` | `debate_summary` |
| `final_answer(summary, report)` | luôn | thường + `finalize` | `final` (report: claim + `claim_type`, `source_refs`, hạn chế) |
| `report_failure(category, blocker)` | luôn | thường | `failure` `model_reported_failure`, message `<category>: <blocker>` |
| *(outcome kind mới)* | luôn | thường | outcome đó (§2.4) |

"Bước thường" = `act`, `synthesize`, `revise`, `repair`, `step_decided`, `plan_decided`. Tool/dữ liệu được gọi ở bước thường; lượt cuối
(`finalize`, Spec 036) và bước tranh luận chỉ có function của bước đó.

`report_failure` bị giới hạn: `category` ∈ `outside_responsibility` | `capability_missing` | `impossible_request`,
`blocker` bắt buộc khác rỗng; mô tả function nói rõ không dùng khi đang chờ kết quả tool (kết quả luôn có ở lượt sau) và
thiếu dữ liệu thì trả `final_answer` kèm `limitations`.

Kích thước (ký tự JSON, đo bằng code): schema `_Decision` 12 396 mỗi lượt; danh mục native của agent không tool 5 010,
agent `read_metrics` 6 001, agent điều phối có giao việc + effect 9 651 (`propose_effect` 3 474, `final_answer` 2 300).
Ở protocol native `input_schema` của tool connector nằm trong function thay vì trong context JSON (`tools` không còn
trong context). Integration GSM (manifest fleet-db + Drive giả lập đã pin): A01 có 12 function, A02/A03 có 13, **mọi
function strict** (kể cả 7 tool connector) — dưới mức gợi ý < 20 của OpenAI.

### 2.2. Ổn định cho prompt cache

`tools` là cả danh mục của agent trong run (+ `code_interpreter`, §5); bước giới hạn bằng `tool_choice`, không bằng cách
đổi `tools`:

- Bước cho mọi function → `tool_choice: "required"` (lượt nào cũng phải gọi function; không có lượt trả chữ).
- Một function (`finalize`, `debate_assess`, `debate_summarize`) → `{"type": "function", "name": …}`.
- Còn lại (ví dụ đã mở tranh luận nên không còn `open_debate`, hoặc không có `assess_debate` ở bước thường) →
  `{"type": "allowed_tools", "mode": "required", "tools": [...]}`.
- `parallel_tool_calls: true` mọi bước: tham số này nằm trong khóa prompt cache của OpenAI (Spec 046); bước chỉ có hành
  động điều khiển vẫn bị luật "đứng một mình" của parser chặn lời gọi kèm.

### 2.3. Schema strict

- Function của platform: model Pydantic → `openai.lib._pydantic.to_strict_json_schema` (như `responses.parse` dùng cho
  `_Decision`) → `_strict_node` bỏ từ khóa chỉ để validate. Dùng lại các model con của `_Decision` (`_MetricQueryDecision`,
  `_ReportDecision`, `_ProposalDecision`, …) nên cùng hình dạng args và cùng hàm đổi sang outcome (`_metric_query`,
  `_proposal`).
- Tool connector (`strict_schema`): mọi property thành bắt buộc, property tùy chọn thành nullable (`type: [t, "null"]`,
  enum thêm `null`), `additionalProperties: false`, `const` → `enum`, `oneOf` → `anyOf`. Giữ từ khóa structured output
  nhận (`pattern`, `format` trong danh sách hỗ trợ, `minimum`/`maximum`/…, `minItems`/`maxItems`, `enum`, `anyOf`, `$ref`
  nội bộ, `$defs`); bỏ `title`, `default`, `examples`, `minLength`, `maxLength`, `uniqueItems`, … (gate vẫn validate
  theo schema gốc).
- Không biểu diễn được (object key tự do — kể cả object không khai `properties`, `additionalProperties` là schema,
  `allOf`/`not`/`if`/`patternProperties`, nhiều kiểu trong `type`, `$ref` ngoài) → function đó `strict: false` với schema
  gốc; tool khác vẫn strict. Args vẫn qua gate như protocol decision.
- Args của tool strict: property tùy chọn model để `null` được bỏ trước khi vào gate nếu schema gốc không nhận `null`
  (`strip_optional_nulls`), nên `{"view": "a", "limit": null}` vào gate là `{"view": "a"}`.

### 2.4. Registry, outcome kind mới, Spec 042

- `register_control(ControlSpec(...))`: tên, outcome kind, mô tả, model args, hàm args → outcome và outcome → args,
  bước, điều kiện có trong danh mục (`available`) và được gọi ở lượt (`allowed_when`).
- Outcome kind trong union `Outcome` chưa có spec đăng ký → `derived_controls` **tự sinh** function: tên
  `FUNCTION_NAMES.get(kind, kind)`, mô tả `FUNCTION_DESCRIPTIONS.get(kind)` hoặc docstring của model, tham số = field
  của model (bỏ `outcome_kind`, strict nếu được), outcome = `{**args, "outcome_kind": kind}`, là hành động điều khiển, gọi
  ở bước thường.
- **Spec 042** (`plan_proposal`): đăng ký `ControlSpec` riêng `propose_plan` (args = `_PlanStepDecision` của protocol
  decision, có mô tả từng field), chỉ có trong danh mục khi agent có `planning` (`context.planning`); outcome validate
  bằng `PlanProposalOutcome` như protocol decision, graph/route của Spec 042 không đổi. `delegate` có `plan_step_id`.
  Test: `test_new_outcome_kind_appears_as_function_automatically` (model giả `fixture_review`).

## 3. Một lượt model: lời gọi song song, hành động điều khiển đứng một mình

### 3.1. Đọc response (`NativeCatalog.parse`)

| Response | Kết quả |
| --- | --- |
| 1..`MAX_PARALLEL_TOOL_CALLS` (8) lời gọi tool/dữ liệu | `ToolBatchOutcome(calls=[ToolRequestOutcome \| ToolCallOutcome…], call_refs=[call_id…])` |
| Đúng một hành động điều khiển | Outcome tương ứng (bảng §2.1) |
| Không có lời gọi function | `model_output_invalid` |
| Hành động điều khiển + lời gọi khác | `model_output_invalid`: "<x> là hành động điều khiển, phải là lời gọi DUY NHẤT của lượt…" |
| Function không có / không được gọi ở bước này, args sai schema, quá 8 tool, `call_id` rỗng/trùng | `model_output_invalid` kèm lý do |

`model_output_invalid` đi đúng đường sửa output của protocol decision (Spec 036): graph gửi lỗi cho model sửa **một
lần** (`model.output_invalid_retry`, lượt sửa tính ngân sách), vẫn sai thì lượt cuối không tool. Message lặp lại trong
`feedback` của context. Chữ model trả kèm function call (nếu có) bị bỏ qua.

Lời gọi `sandbox:turn-<n>` trong citation đổi sang `sandbox:<call_id>` như protocol decision.

### 3.2. Graph chạy lô (`graphs.py`, không thêm node)

- `ToolBatchOutcome` là envelope **chỉ của protocol native**; mọi phần tử là đúng outcome nội bộ của protocol decision.
  `unbatch` (trong `step`): `last_outcome` = lời gọi đầu, `native_call_ref` = `call_id` của nó, phần còn lại vào
  `pending_tool_calls`; route như một `tool_request`/`tool_call` lẻ. Lượt model khác xóa hai key này.
- `run_tool` chạy lời gọi hiện tại rồi lần lượt lời gọi còn lại **trong cùng node** (không thêm superstep, recursion
  limit giữ nguyên). Mỗi lời gọi qua đúng `_run_tool` cũ: gate `tool.execute`/scope (Spec 012/039), luật duyệt corpus,
  loop guard (Spec 036), `result_notes` (Spec 041), dòng hoạt động `tool.call_started/finished` (Spec 025), span tracing.
- Dừng lô ở lời gọi: chờ quyền (`access_pending`) → lời gọi đó ở lại `last_outcome`, chạy lại sau khi requester trả lời
  rồi chạy tiếp phần còn lại; cần duyệt corpus (`step_pending`) → duyệt thì chạy đúng lời gọi đó rồi tiếp; từ chối → lượt
  model mới, phần còn lại bỏ; run `failed` (drift…) hoặc loop guard kích hoạt lượt cuối → phần còn lại bỏ. Corpus đã bị
  từ chối trong run (không hỏi lại) không dừng lô.
- Chặn làm lại hành động đã bị từ chối (Phase H): lô có một lời gọi đã bị từ chối là bị chặn (`is_rejected`).
- Lời gọi có kết quả → `native_calls` (state, mới): `{call_id, call, result: "<field>:<index>"}`. Kết quả từ effect tool đã
  duyệt, bước đã duyệt (`apply_step`), file đính kèm, lần chạy code không có `call_id` của model → không ghép.

### 3.3. Ngân sách (Spec 036)

- **Một response = một lượt model**, dù có N lời gọi song song: `model_steps` +1, token của response tính một lần; lô N tool
  không tốn thêm lượt model (protocol decision cần N lượt cho N tool). Dòng ngân sách gửi model nói rõ điều này.
- Lời gọi tool vẫn tính như cũ: không tốn lượt model; loop guard đếm từng lời gọi (lỗi y hệt lặp lại trong cùng lô cũng
  tính); thời gian chạy tool tính vào thời gian của cây như mọi đoạn worker.
- Trần 8 lời gọi mỗi response là hằng số platform (`MAX_PARALLEL_TOOL_CALLS`, Q43.3).

## 4. Input của request native

Thay bằng [Spec 046](046-append-only-model-input.md) (input chỉ nối thêm, dùng chung cho hai protocol): lượt sau = input
lượt trước + output của response (lời gọi function, reasoning — bằng `item_reference` khi provider lưu response) +
`function_call_output` của từng lời gọi (`ModelContext.native_calls`: `call_id` → vị trí kết quả trong state; nội dung đọc
từ view nên lược kết quả cũ của Spec 041 vẫn áp, theo đợt) + message của lượt. Phần còn giữ từ thiết kế ban đầu:

- Mọi lời gọi function trong input đều có đúng một `function_call_output`: kết quả tool, hoặc `{"status":
  "not_executed"}` khi lời gọi không chạy (lô dừng vì chờ quyền/duyệt bị từ chối, tạm dừng có chỉ dẫn, response sai luật).
  Hành động điều khiển hợp lệ nhận `{"status": "handled"}`; dữ liệu thật của chúng (kết quả con, history câu hỏi/trả lời,
  phiếu duyệt, feedback) nằm ở message sau như protocol decision, giữ luật history của AGENTS.md.
- Instructions (ổn định trong run) dùng `native_rules` thay phần nói về envelope outcome; phần chung (agent, role, skill,
  tool/agent được phép) giữ nguyên. Chỉ dẫn bước dùng `NATIVE_PHASE_GUIDE`.
- Kiểm quyền trước lượt model (`AuthorizedContextModel`) chạy trên cùng context (kết quả vẫn ở `tool_results`/
  `metrics_results`/`knowledge_results`); `native_calls` và `transcript` không bị gom làm `source_id`.

## 5. Sandbox

- Protocol native: agent bind `code_sandbox` có `code_interpreter` (container của run) trong `tools` ở **mọi lượt** của
  run, kể cả khi chưa có file → danh sách tool không đổi giữa chừng (Q41.6). Lượt `finalize` không mở sandbox như cũ.
- Chỉ dẫn bước giữ: file có sẵn, cite `sandbox:turn-<n>`, "không chạy code giữ chỗ (`print("noop")`, `# no-op`)"; chưa có
  file thì "không chạy code ở lượt này; gọi tool khai `result: file` để tạo file".
- Container hết hạn giữa request: tạo lại rồi gọi lại một lần, chỉ thay tool hosted, giữ các function.
- Protocol decision giữ hành vi Spec 024/041 (chỉ gắn khi có file).

## 6. Stream, dòng hoạt động, tracing

- Stream câu trả lời (Spec 021): lượt không stream gọi `responses.create`; lượt stream đọc
  `response.function_call_arguments.delta` của output item `final_answer` và phát chữ `summary` (cùng
  `FinalAnswerExtractor`). Lượt không ra `final` hợp lệ → sink bỏ phần đã stream như cũ.
- Dòng hoạt động (Spec 025): bước có lô tool là một bước `tool_call`; mỗi lời gọi một dòng `tool.call_started/finished`.
- Tracing (Spec 038): span `tool:<id>` của từng lời gọi vẫn do `TracedToolPort` tạo (graph gọi port như cũ). Span `llm`:
  `TracedOpenAI` bọc thêm `responses.create`; input ghi `function_call`/`function_call_output`, danh sách tool ghi
  `function:<tên>`; output ghi `function_calls` (tên, `call_id`, args).

## 7. Model scripted

- Rule khai `outcome` (như cũ) hoặc `calls: [{name, arguments}]` (lời gọi function, placeholder thay trong `arguments`).
- `protocol="native"`: mỗi lượt dựng danh mục + transcript như port OpenAI (Spec 046) và kiểm bất biến
  (`transcript.check_transcript`: mỗi lời gọi có đúng một `function_call_output` cùng `call_id` đứng sau, `call_id` không
  trùng, tên có trong `tools`); rule `outcome` được đổi sang lời gọi tương ứng (`NativeCatalog.calls_for`) rồi đọc lại
  qua đúng parser, nên mọi kịch bản cũ chạy được ở protocol native. Lỗi parser → `model_output_invalid` (graph cho sửa như
  model thật). Lời gọi nối vào transcript như output của model thật.
- `protocol="decision"` nhận rule `calls` một lời gọi.

## 8. Cấu hình (ADR 007)

| Biến | Mặc định | Giá trị | Ý nghĩa |
| --- | --- | --- | --- |
| `CAI_MODEL_PROTOCOL` | `native` | `native` \| `decision` | Protocol cho run mới; pin trong snapshot |

Hằng số platform (không phải env): `MAX_PARALLEL_TOOL_CALLS = 8`, `DESCRIPTION_MAX_CHARS = 1024` (mô tả tool connector).

## 9. Tương thích

- Không thêm/đổi node graph: `GRAPH_VERSION` giữ 3. Key state mới (`native_call_ref`, `pending_tool_calls`,
  `native_calls` = `{call_id, result}`) thiếu = rỗng; checkpoint đang chạy resume được. Không migration.
- Đổi mặc định sang `native` chỉ áp cho run mới (pin trong snapshot); run đang chạy (thiếu field) giữ `decision`.
- Snapshot: field `model_protocol` chỉ ghi khi `native`; run cũ giữ digest.
- `ModelContext.native_calls` (mặc định rỗng) không gửi model như context.
- Union `Outcome` thêm `ToolBatchOutcome` (`tool_batch`); chỉ protocol native sinh ra, graph tách trước khi route.
- Protocol decision: schema và hành vi không đổi; input theo Spec 046 (append-only) như protocol native. `_execute`
  tách từ `decide` để hai protocol dùng chung đường gọi provider/sandbox/usage.

## 10. Chuẩn ngành

| Mẫu | Tham chiếu | Ở cAI |
| --- | --- | --- |
| Function calling strict: `additionalProperties: false`, mọi field bắt buộc, field tùy chọn nullable; constrained decoding | OpenAI function calling (https://developers.openai.com/api/docs/guides/function-calling): "Setting `strict` to `true` will ensure function calls reliably adhere to the function schema"; Structured Outputs, Supported schemas (https://developers.openai.com/api/docs/guides/structured-outputs#supported-schemas) | `strict_schema`, `to_strict_json_schema`; fallback `strict: false` theo từng tool |
| Nhiều lời gọi một lượt, `parallel_tool_calls`; `tool_choice` auto/required/forced/`allowed_tools` | Cùng tài liệu: "The model may choose to call multiple functions in a single turn"; bốn chế độ `tool_choice` | Tool song song; hành động điều khiển đứng một mình; `allowed_tools` giữ `tools` ổn định |
| Kết quả trả bằng `function_call_output` theo `call_id` (agent loop) | Cùng tài liệu ("function_call_output" + `call_id`) | transcript Spec 046 ghép cặp; `check_transcript` |
| Ít function mỗi lượt | Cùng tài liệu: "Aim for fewer than 20 functions available at the start of a turn" | Danh mục theo binding (Spec 039) + context; ~10–15 ở GSM |
| Reasoning item đi kèm lời gọi tool | Cùng tài liệu: với reasoning model, reasoning item của response có tool call "must also be passed back" | Spec 046: `item_reference` theo id (provider lưu response), fallback bỏ tham chiếu |
| Handoff là tool; `tool_use_behavior`; output cuối có kiểu | OpenAI Agents SDK: handoffs (https://openai.github.io/openai-agents-python/handoffs/), agents/`output_type`, `tool_use_behavior` (https://openai.github.io/openai-agents-python/agents/) | `delegate` là function; `final_answer` có schema report; hành động điều khiển kết thúc lượt |
| Cùng vòng lặp ở Anthropic | Claude tool use (https://docs.claude.com/en/docs/agents-and-tools/tool-use/overview): `tool_use` → `tool_result` theo `tool_use_id`, song song mặc định, `strict` tool | Thiết kế trung lập: registry sinh từ outcome nội bộ, không phụ thuộc định dạng một provider |

Khác biệt có chủ ý:

- Hành động điều khiển nhận `function_call_output` `handled` (để input hợp lệ); kết quả thật của chúng là dữ
  liệu có cấu trúc của platform (kết quả con, phiếu duyệt, history) ở message sau, giữ luật history và kiểm quyền hiện có.
- Không dùng `previous_response_id`: transcript nằm trong state của run (Spec 046 §2) để resume trên worker khác, lược kết
  quả theo đợt (Spec 041) và kiểm quyền trước mỗi lượt vẫn đúng.

## Kiểm chứng

- Unit `tests/unit/test_native_protocol.py`: danh mục theo agent/bước (chỉ built-in được bind, tool connector của context,
  hành động có trong context, `propose_plan` khi có `planning`; `tool_choice` theo bước, `tools` và `parallel_tool_calls`
  không đổi); schema strict + fallback từng tool + bỏ null tùy chọn; bảng ánh xạ **mọi outcome kind** native ↔ decision
  (kể cả `plan_proposal`, `request_step_approval` giao việc) ra cùng outcome và đổi ngược; outcome kind mới tự có
  function; lời gọi song song → lô; điều khiển lẫn tool / không có lời gọi / quá trần / sai bước → `model_output_invalid`;
  port: không có schema `_Decision`, lượt sau nối `function_call_output` đúng `call_id` sau lời gọi, stream `summary` từ
  args `final_answer`, sandbox gắn mọi lượt kể cả không file (decision giữ cũ); graph: lô 3 lời gọi qua gate từng cái và
  chỉ tính 1 lượt model, chờ quyền giữa lô chạy lại đúng lời gọi rồi tiếp, lỗi trộn điều khiển được sửa một lần qua graph;
  pin protocol trong snapshot (decision giữ digest), env validate (mặc định `native`); model scripted; tracing.
- Integration (PostgreSQL + HTTP + runner thật, client OpenAI giả): `tests/integration/test_native_protocol_flow.py` —
  cây run gốc + 2 run con + `read_metrics` + phiếu duyệt effect ở `_sample` chạy ở hai protocol ra cùng trạng thái, phiếu
  duyệt, citation, effect, số lượt mỗi agent; snapshot pin `native`; request native có cặp `function_call`/`output`.
  `tests/integration/test_green_sm_flow.py::test_native_protocol_parallel_tools_sandbox_whole_run_append_only_and_citations`
  — GSM: A01 `propose_plan` → duyệt → giao việc có `plan_step_id`; A02 gọi song song describe + export (mỗi lời gọi một
  audit `tool_call`, 2 lượt model); mỗi lượt bắt đầu bằng nguyên văn input lượt trước; sandbox gắn từ lượt đầu của A01;
  câu trả lời cite đúng nguồn sandbox của con.
- Model scripted / dữ liệu tổng hợp: không chứng minh chất lượng suy luận của model thật. Đo cache với model thật: Spec
  046 §Đo.

## Câu hỏi mở

- Q43.1 (đã xử lý): mặc định đổi sang `native` sau khi Spec 046 giải Q43.2 và các suite + luồng scripted xanh ở cả hai
  protocol. Còn cần: chạy lại các câu hỏi GSM với model thật ở cả hai protocol (số lượt, token, cột `cache` của
  `usage:report`, số `model_output_invalid`, lượt code giữ chỗ); nếu `native` kém hơn, đặt `CAI_MODEL_PROTOCOL=decision`.
- Q43.2 (đã xử lý ở Spec 046): reasoning item nối lại bằng `item_reference` theo id (provider lưu response như mặc định
  hiện hành), không lưu nội dung cục bộ; provider từ chối tham chiếu (`store: false`/ZDR) → bỏ tham chiếu, gọi lại.
- Q43.3: Trần 8 lời gọi song song mỗi response là hằng số. Có cần env (ADR 007) hoặc trần theo agent không?
- Q43.4: `report_failure` dùng mã chung `model_reported_failure` + `category` trong message. Có cần mã riêng theo category
  (FE/thống kê) không? Ba category hiện tại có đủ không?
- Q43.5 (đã xử lý): sau AB-04 (xin duyệt bước gọi tool đọc bị trả lại), `request_step_approval` chỉ mang `delegate`
  (strict) hoặc null; không còn `arguments_json`.
- Q43.6: Tool connector có schema không strict được (object tự do…) chạy `strict: false`. Manifest của fleet-db/Drive
  trong integration đều strict được; có muốn Template validator cảnh báo tool không strict được không?
