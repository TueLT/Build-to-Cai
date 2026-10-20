# SPEC 046 — Input model chỉ nối thêm (prompt cache) và mức suy nghĩ theo model

- Trạng thái: **Draft** — đã cài đặt trên worktree, chờ Project Lead review. §7 đã đo với model thật (xem §Đo).
- Issue/PR: chưa có.
- Owner và nhóm phối hợp: chưa phân công.
- Người/ngày phê duyệt: chưa có.
- Finding gốc: [kiểm thử hành vi agent 01/10](../reviews/agent-behavior-test-2026-10-01.md) AB-06 (§8 "AB-06 — nguyên
  nhân thật", đo trực tiếp 02/10), AB-13 (chi phí token), AB-19 (reasoning effort).
- Quyết định nền: [Spec 036](036-run-budgets.md) (ngân sách, lượt cuối), [Spec 041](041-context-efficiency.md) (lược kết quả
  tool theo đợt, prefix ổn định), [Spec 043](043-native-function-calling.md) (function calling gốc), [Spec 044](044-lease-fencing.md)
  (checkpoint có fencing), [Spec 045](045-pause-and-redirect.md) (tạm dừng), [Spec 033](033-org-model-settings.md) (catalog
  model), ADR 007 (thông số từ env).
- Không đổi: quyền của run = requester ∩ agent ∩ task; kiểm quyền nguồn trước mỗi lượt model; luật history (AGENTS.md);
  outcome nội bộ và graph (không thêm node, `GRAPH_VERSION` giữ 3); không migration.

## Vấn đề

Đo trực tiếp với OpenAI (02/10, review §8): gửi lại đúng input lượt 1 → cache 24 067/24 070 token; input lượt 2 giống lượt 1
tới ký tự 55 995/56 310 (chỉ khác phần kết quả mới) → cache chỉ 3 390 (≈ system prompt); tách context thành message ổn
định + message thay đổi cũng không đổi; gửi X = system + context ổn định rồi Y = X + kết quả mới → cache 23 945.

Tài liệu OpenAI (GPT-5.6+) giải thích: provider chỉ tra cache tại **ranh giới tra cứu** (breakpoint ngầm ở cuối request,
tối đa 20 điểm kết thúc message trước đó, breakpoint tường minh), và chỉ **ghi** cache tại breakpoint — phần đầu của một
request dài hơn không được ghi riêng. Harness dựng lại một context JSON mỗi lượt và chèn kết quả mới vào giữa (trước
`budget`), nên không lượt nào bắt đầu bằng **toàn bộ** input của lượt trước → mỗi lượt chỉ cache được system prompt.

Ngoài ra (AB-19): không khai được `reasoning.effort` theo model; lượt quyết định dùng mặc định của provider.

## Mục tiêu

1. **Append-only**: input lượt N+1 = nguyên văn input lượt N (từng byte) + output lượt N + phần mới. Message ổn định đầu
   (agent, corpus `full_context`, danh mục, history, objective, file…) giống hệt mọi lượt của run.
2. Hai protocol (Spec 043 `native`, `decision`) cùng cơ chế. Reasoning item được trả lại đúng khuyến nghị của OpenAI.
3. Lược kết quả (Spec 041) **theo đợt**: chỉ viết lại item cũ khi đợt lược kích hoạt; lượt khác giữ append-only.
4. Resume (duyệt, trả lời, kết quả con, tạm dừng, chờ quyền) nối thêm, không dựng lại.
5. AB-19: `reasoning_effort` tùy chọn theo model trong catalog.

## Ngoài phạm vi

- `prompt_cache_key`/`prompt_cache_options`: chưa dùng. Breakpoint tường minh (`prompt_cache_breakpoint`): dùng từ §7.
- Ghi đè `reasoning_effort` theo org (Spec 033, cần migration + API + UI): chưa làm.
- Đổi cách lượt cuối (`finalize`) dùng schema `_FinalDecision` (protocol decision) hoặc bỏ sandbox: lượt cuối vẫn có thể
  mất cache một lần (§4).

## 1. Transcript của run (`harness/runtime/transcript.py`)

Mỗi run (một agent) có **transcript** trong state graph (`model_transcript`, dict JSON trong checkpoint): danh sách item
input đã gửi + output đã nối, kèm dấu vết để lượt sau chỉ nối phần mới:

| Field | Ý nghĩa |
| --- | --- |
| `protocol`, `model` | Đổi một trong hai → dựng lại |
| `entries[]` | `{i: item input, r: ref kết quả (`tool_results:3`…), o: output, call: call_id, alt: item dựng lại}` |
| `stable`, `lists` | Digest khóa ổn định; digest từng phần tử của khóa danh sách chỉ dài thêm (`history`, `attachments`) |
| `sent`, `children` | Ref kết quả / `assignment_id` kết quả con đã gửi |
| `turn` | Digest `planning`/`proposal`/`plan`/`debate` lần gửi trước (chỉ gửi lại khi đổi) |
| `pending` | Lời gọi function của response trước chờ `function_call_output` (native) |
| `refs`, `turns`, `rebuilds` | Còn dùng `item_reference`; số lượt; số lần dựng lại |

Một lượt (`begin_turn` → gọi provider → `finish_with_response`), theo thứ tự nối:

1. Lượt đầu / dựng lại: message `user` ổn định (`STABLE_KEYS`: `agent_id`, `run_id`, corpus `full_context`, `tools` — chỉ
   protocol decision, `corpora`, `delegates`, `effects`, `members`, `debate_option`, `history`, `objective`, `input_refs`,
   `attachments`; ảnh đính kèm lưu dạng `file_id`, port đổi thành data URL lúc gửi — không lưu byte ảnh trong state).
2. `function_call_output` cho từng lời gọi đang chờ (native): kết quả theo `ModelContext.native_calls` (`call_id` → vị
   trí kết quả); hành động điều khiển hợp lệ nhận `{"status": "handled"}` (kết quả thật ở message sau); lời gọi không chạy
   (lô dừng, tạm dừng có chỉ dẫn, response sai luật) nhận `{"status": "not_executed"}`.
3. Phần ổn định dài thêm (history sau trả lời/tạm dừng, file đính kèm mới): một message chỉ chứa phần thêm.
4. Viết lại tại chỗ item kết quả mà view đổi cách hiển thị (§3).
5. Kết quả mới chưa gửi: mỗi kết quả một message `user` (`{"tool_results": [r]}`, `metrics_results`,
   `retrieved_knowledge`) — gồm file đính kèm, lần chạy code, tool ghi đã duyệt, bước đã duyệt, mọi kết quả của protocol
   decision.
6. Kết quả con mới (`child_results`, đã cô đọng theo Spec 041).
7. Message `user` của lượt: `planning`/`proposal`/`plan`/`debate` khi đổi, `feedback`, `phase`, `budget`.
8. Message `developer`: chỉ dẫn của bước (như Spec 041 §3).

Sau response: nối output (§2) và ghi `pending`. Port publish transcript qua contextvar (`transcript_capture`); `_Meter`
của graph đưa transcript lượt trước vào `ModelContext.transcript` và ghi transcript mới vào state cùng update với outcome
(lượt gọi lại model trong cùng node — sửa output, bị từ chối — nối tiếp transcript vừa publish). Message sau message đầu là
**phần bổ sung**: field danh sách nối thêm, field khác là giá trị mới; instructions nói rõ điều này.

**Dựng lại** (một lần mất cache) chỉ khi phần ổn định đổi không phải kiểu "dài thêm": danh bạ/effect/delegate/corpus/tool
đổi (quyền, khả dụng), `debate_option` mất khi mở tranh luận, history bị thay bằng ghi chú vì mất quyền nguồn
(`AuthorizedContextModel._readable_history`) — nội dung cũ không còn được gửi; hoặc đổi protocol/model; hoặc checkpoint cũ
chưa có transcript.

## 2. Output của lượt trước và reasoning item — chọn transcript trong state, không `previous_response_id`

OpenAI khuyến nghị trả lại reasoning item kèm lời gọi tool; GPT-5.6 mặc định đưa reasoning các lượt trước vào context
(`all_turns`). Hai cách:

| | `previous_response_id` (+ `store`) | Transcript trong state (chọn) |
| --- | --- | --- |
| Riêng tư/ZDR | Cần `store: true` | Mặc định cũng dựa `store` (tham chiếu theo id), có đường lùi khi không lưu |
| Resume sau crash/tạm dừng/chờ người (Spec 044/045) | Chuỗi ở provider; nhánh của worker bị fence có thể lệch state; hết hạn 30 ngày | State có fencing là nguồn duy nhất; worker khác dựng đúng input |
| Lược theo đợt (Spec 041), lượt cuối thấy đủ | Không viết lại được item cũ; phải bỏ chuỗi | Viết lại đúng item cần lược |
| Kiểm quyền trước mỗi lượt / mất quyền nguồn | Nội dung cũ đã nằm ở provider | Dựng lại không còn nội dung bị thu quyền |
| Chi phí token | Như nhau (OpenAI tính lại toàn bộ input của chuỗi) | Như nhau |

Output được nối:

- Mọi output item của response có id và transcript còn dùng tham chiếu → mỗi item một `{"type": "item_reference", "id"}`
  theo đúng thứ tự (reasoning, code interpreter, message, function_call). Provider dựng lại đúng output đã lưu; repo không
  lưu nội dung reasoning (giữ quyết định không lưu I/O model cục bộ). Response đang được lưu ở provider như hiện nay
  (`store` mặc định của Responses API; harness không đặt).
- Item dựng lại giữ ở `alt`: native = `function_call {call_id, name, arguments}`; decision = message `assistant` chứa
  outcome đã trả (cùng nội dung `last_outcome` vốn có trong state).
- Provider từ chối tham chiếu (`store: false`, zero data retention, hết hạn: `BadRequestError`/`NotFoundError` nói về item)
  → `drop_references`: bỏ mọi `item_reference`, dùng `alt`, gọi lại một lần; transcript ghi `refs: false` và từ đó không
  tham chiếu nữa (mất cache một lần). Không có id (client giả, model scripted) → nối `alt` luôn.

## 3. Lược kết quả theo đợt (Spec 041) trong transcript

- Item mang kết quả có `ref`. Mỗi lượt, item được dựng lại từ **view** của context (`view_state`/`cleared_keys` của Spec 041,
  không đổi) và so với bản đã gửi; khác thì viết lại **tại chỗ** (function_call_output hoặc message kết quả).
- `cleared_keys` vốn lược theo đợt và "đã lược thì giữ lược", nên chỉ lượt kích hoạt đợt lược viết lại các item cũ (một lần
  mất cache phần sau item đầu bị viết); lượt sau lại nối thêm. Như Anthropic context editing: "clear enough tokens to make
  the cache invalidation worthwhile" (`clear_at_least`).
- Lượt cuối (`finalize`, view đủ) viết các item đã lược về nguyên văn (một lần mất cache).
- Kết quả con, message của lượt, message ổn định không bị viết lại.

## 4. Tham số request ổn định cho cache

OpenAI liệt kê tham số làm mất cache: `model`, `tools`, `parallel_tool_calls`, `text.format`, `reasoning.effort`,
`text.verbosity`, `context_management`. Áp dụng:

- `instructions` chỉ phụ thuộc khả năng ổn định của agent: khối tranh luận theo "là moderator" (không đổi khi mở tranh
  luận); khối kết quả tool không còn phụ thuộc "đã có kết quả" (protocol decision). Còn đổi khi file đính kèm xuất hiện giữa
  run (hiếm).
- Native: `tools` cả danh mục + `code_interpreter` mọi lượt; bước giới hạn bằng `tool_choice`; `parallel_tool_calls: true`
  mọi bước (Spec 043 §2.2 sửa). Lượt cuối không mở sandbox → `tools` khác → mất cache lượt cuối.
- Decision: `text_format` `_FinalDecision` ở lượt cuối và `code_interpreter` chỉ khi sandbox có file (Spec 024) → mất cache
  ở hai thời điểm đó.
- `reasoning.effort` cố định theo model (§6).

## 5. Ràng buộc và tương thích

- Pin, fencing, tạm dừng: transcript là một key state như mọi key khác nên đi qua `FencedPostgresSaver` (Spec 044); node
  lỗi thì không có update, lượt chạy lại dựng đúng từ transcript cũ. Tạm dừng ở `run_tool` kèm chỉ dẫn bỏ cả lô còn lại
  (`pending_tool_calls`), lời gọi đó nhận `not_executed`.
- Kiểm quyền: `AuthorizedContextModel` không gom `source_id` từ `transcript`/`native_calls`; nội dung trong transcript là
  bản dựng từ chính các field của context đã kiểm (kết quả của run, kết quả con, history đã lọc). Nguồn bị thu quyền → run
  chờ quyền trước khi transcript được gửi lại; history bị lược → dựng lại.
- Checkpoint: transcript ghi một lần mỗi lượt model (LangGraph ghi lại cả giá trị key) — dung lượng checkpoint tăng theo
  tổng input của run (cùng bậc với `tool_results`). Ảnh không nằm trong state.
- Checkpoint cũ thiếu `model_transcript` resume được (lượt đầu dựng mới). Không migration, `GRAPH_VERSION` giữ 3.
- Ngân sách (Spec 036/041): không đổi cách tính; token đọc từ cache tính theo `CAI_BUDGET_CACHED_INPUT_WEIGHT`.

## 6. AB-19 — `reasoning_effort` theo model

- `configs/models.json`, mỗi model: `"reasoning_effort": "minimal" | "low" | "medium" | "high"` (tùy chọn; `ModelBinding`
  validate, giá trị khác → catalog không nạp). Không khai = không gửi (mặc định provider); không khai thì không ghi vào
  snapshot (digest run cũ không đổi). Model pin trong snapshot của run nên run giữ effort lúc tạo.
- Port gửi `reasoning: {effort}` (gộp với `summary` của Spec 025 nếu có). Model từ chối tham số (`BadRequestError` nhắc
  `reasoning`/`effort`) → gọi lại không có `effort`, nhớ theo model (như đường lùi tóm tắt suy nghĩ).
- Đề xuất (chưa đặt): GSM A01 (`model-gsm-orchestrator`, lập kế hoạch/tổng hợp) = `medium`; đo trên eval/câu hỏi GSM trước
  khi chốt (trace T1b: lượt đầu A01 chỉ 38 reasoning token). Đổi effort làm mất cache (tham số thuộc khóa cache) nên chỉ đổi
  theo model, không theo lượt.

## 7. Prefix dùng chung giữa các run

§1–§6 cho cache tốt **trong** một run; lượt đầu của run mới hầu như không dùng lại được gì (đọc code; chưa đo provider):

- `instructions` mang phần theo requester: chỉ mục memory (F16: kho chung + kho riêng của requester, đổi mỗi khi agent ghi),
  danh sách agent được giao việc (delegates ∩ quyền, Spec 015) và agent thiếu quyền. GPT-5.6 chỉ tra cache tại breakpoint
  (cuối khối developer đầu, ranh giới message, breakpoint tường minh), nên instructions khác một byte là mất cả khối tools +
  instructions (≈20k token với GSM A01, ≈12k với agent chuyên môn).
- Message ổn định gộp context + history + objective: ranh giới message duy nhất nằm sau objective (mới mỗi run), nên mỗi
  lượt hỏi tiếp trong hội thoại gửi lại toàn bộ history chưa cache (history của run gốc không có trần).

Thay đổi:

- **Instructions chỉ theo agent + Template.** Bỏ khối memory; dòng "Agent được phép giao việc" thành câu cố định trỏ tới
  `delegates` của input; hướng dẫn về agent thiếu quyền có khi agent khai delegates (không theo requester) và đòi đủ hai
  ý: nói "bạn chưa có quyền dùng <agent>" và hỏi có gửi ticket không. Danh sách thiếu quyền → `unavailable_delegates` trong
  message của yêu cầu, cạnh objective (browser pass 19/10: để ở message context thì model nói thiếu quyền nhưng bỏ lời đề
  nghị ticket); memory → `memory` trong message của yêu cầu (sau history, vì đổi khi agent ghi). Guardrail coi memory là
  dữ liệu đầu vào nên vị trí mới khớp quy tắc.
- **Phần ổn định tách ba phần** (`transcript._stable_entries`): (1) message context — `agent_id`, corpus nạp sẵn, `tools`
  (decision), `corpora`, `delegates`, `effects`, `members`, `debate_option` và chú giải nguồn của nó; (2) mỗi tin history
  một message (kèm chú giải của nguồn mới); (3) message của yêu cầu — `objective`, `unavailable_delegates`, `memory`,
  `input_refs`, `attachments` (kèm ảnh), `conversation_files`. Thứ tự gán handle không đổi. Dạng gộp (`stable_body`) vẫn
  dùng để phát hiện thay đổi (digest, danh sách chỉ dài thêm).
- **Breakpoint tường minh** `prompt_cache_breakpoint: {"mode": "explicit"}` ở phần text cuối của message context và tin
  history cuối; gắn lúc gửi (`input_items`), không lưu trong checkpoint. Cùng breakpoint ngầm cuối request: 3/4 lượt ghi một
  request được phép. Run sau của cùng hội thoại có history cũ là tiền tố nguyên văn, và cuối tin history cuối cũ là ranh giới
  message trong request mới → tra trúng phần run trước đã ghi. Model từ chối tham số (`BadRequestError` nhắc
  `prompt_cache_breakpoint`) → bỏ khỏi input, nhớ theo model, gọi lại (như §6).
- `TRANSCRIPT_VERSION = 3`: transcript cũ dựng lại một lần (mất cache một lần).
- Giá GPT-5.6: ghi cache 1,25×, đọc 0,1× (mỗi token tính một giá, không cộng thêm); breakpoint tường minh không thêm chi phí
  so với breakpoint ngầm.

Còn khác theo requester/run (ngoài đợt này): chế độ duyệt (Tự động/Duyệt kế hoạch đổi câu chỉ dẫn), `delegates`/`members`/
`effects` theo quyền của requester (message context, khối quy tắc native và danh mục function theo điều kiện — hai người
khác role nên chưa dùng chung prefix: browser pass 19/10, lượt đầu của trưởng xưởng 0 cached ngay sau quản lý),
requester không dùng được agent con nào (danh mục function không có `delegate`), `/skill` (thân skill vào instructions),
file đính kèm/file hội thoại (khối chỉ dẫn theo điều kiện). Chờ người quá 30 phút (TTL `30m` của GPT-5.6, không kéo dài được) vẫn mất cache.

## Chuẩn ngành

| Mẫu | Tham chiếu | Ở cAI |
| --- | --- | --- |
| Cache theo prefix chính xác; tra tại breakpoint; ghi tại breakpoint; append thay vì sửa | OpenAI prompt caching (https://platform.openai.com/docs/guides/prompt-caching): "Append new messages rather than modifying existing ones to preserve the cached prefix"; tham số làm mất cache | §1, §4 |
| Quản lý state hội thoại thủ công: nối mọi output item (kể cả reasoning) vào input lượt sau; hoặc `previous_response_id`; `store` lưu 30 ngày; token chuỗi vẫn tính như input | OpenAI conversation state (https://platform.openai.com/docs/guides/conversation-state) | §2: transcript trong state + `item_reference` |
| Trả lại reasoning item kèm lời gọi tool; stateless dùng `encrypted_content`; GPT-5.6 `all_turns` | OpenAI reasoning (https://platform.openai.com/docs/guides/reasoning) | §2; ZDR → đường lùi bỏ tham chiếu |
| Thứ tự `tools` → `system` → `messages`; đổi ở mức nào làm mất cache mức đó và sau | Anthropic prompt caching (https://platform.claude.com/docs/en/build-with-claude/prompt-caching) | Instructions/tools ổn định; message chỉ nối |
| Breakpoint tường minh trên content block; GPT-5.6: tra breakpoint ngầm + tối đa 20 ranh giới message trước đó + cuối khối developer đầu, tối đa 4 lượt ghi mỗi request, TTL `30m`; ghi 1,25×, đọc 0,1× | OpenAI prompt caching (https://developers.openai.com/api/docs/guides/prompt-caching) | §7 |
| Lược kết quả tool theo đợt, `clear_at_least` để đáng mất cache | Anthropic context editing (https://platform.claude.com/docs/en/build-with-claude/context-editing); context engineering (https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents): tool result clearing | §3 |

## Kiểm chứng

- Unit `tests/unit/test_context_window.py`:
  `test_each_turn_input_starts_with_previous_turn_input_byte_identical[decision|native]` — graph + `OpenAIModelPort` thật
  (client giả): lượt gọi tool (native: hai lời gọi song song), tạm dừng giữa lượt 2 rồi tiếp tục kèm chỉ dẫn, giao việc và
  resume với kết quả con; mỗi lượt N+1 bắt đầu bằng nguyên văn input lượt N (so JSON từng byte), instructions/tools không
  đổi, history thêm và kết quả con được nối, `rebuilds == 0`; native: kết quả lô có `function_call_output` và lời gọi bị bỏ
  khi tạm dừng nhận `not_executed`. `test_clearing_rewrites_only_cleared_items_in_place_then_stays_append_only`,
  `test_stable_change_that_is_not_an_append_rebuilds_transcript`,
  `test_reasoning_and_outputs_carried_by_reference_with_fallback_when_store_is_off`.
- Unit `tests/unit/test_model_port.py`: effort gửi theo catalog, bị từ chối thì gọi lại không có và không gửi lại; validate.
- Unit `tests/unit/test_native_protocol.py`: lượt sau nối `function_call_output` đúng `call_id`.
- Integration `test_green_sm_flow.py` (native, GSM): mỗi lượt của từng agent bắt đầu bằng input lượt trước;
  `test_native_protocol_flow.py`: cây + duyệt ở hai protocol, input native hợp lệ (`check_transcript`). Mọi kịch bản
  scripted dựng transcript (model scripted dùng cùng module).
- Unit `tests/unit/test_prompt_cache_layout.py` (§7): instructions giống nhau giữa hai requester khác memory/quyền; phần ổn
  định tách message context / từng tin history / message của yêu cầu, breakpoint ở message context và tin history cuối;
  run sau trong hội thoại có input lượt đầu trùng nguyên văn run trước tới hết history cũ; model từ chối breakpoint thì gọi
  lại không có và không gửi lại.
- Client giả/kịch bản tổng hợp: chứng minh hình dạng request, không chứng minh số cache của provider.

## Đo

Chưa đo với model thật trong đợt cài đặt này (agent không được nạp `OPENAI_API_KEY`). Công cụ đo:
`npm run cache:probe -- --protocol native|decision --mode append|rebuild [--effort medium]`
(`observability/prompt_cache_probe.py`: graph + port thật, tool/corpus tổng hợp, ~5 request, in `input_tokens` và
`cached_tokens` từng lượt; `rebuild` mô phỏng trước Spec 046). Kỳ vọng theo đo 02/10: `rebuild` chỉ cache ≈ system prompt
từ lượt 2; `append` cache ≈ toàn bộ input lượt trước. §7: `--mode conversation` chạy bốn run nối nhau (A1, B1 khác
requester, A2/A3 hỏi tiếp trong hội thoại); so lượt đầu mỗi run trước/sau §7 (probe không phụ thuộc code §7 nên chạy được
trên commit trước).

Đo §7 (19/10, `gpt-5.6-luna`, `--protocol native --mode conversation`, mỗi phía chạy một lần, trước chạy trước): hit rate
tổng **0,737 → 0,851**. Lượt đầu (input/cached): A2 21 690/0 → 21 731/21 352, A3 21 827/4 484 → 21 923/21 491, B1
21 638/0 → 21 605/4 493 (chỉ instructions + tool dùng chung: lúc đo `unavailable_delegates` còn ở message context nên
message context của B1 khác A, corpus nạp sẵn không dùng lại), A1 lạnh ở cả hai. Các lượt sau trong run đã ≈ 94% cached
từ trước. Browser pass 19/10 (GSM thật, bản sao DB, live model): run gốc hỏi tiếp trong cùng chat 90,4% cached so với
64,8% của run gốc đầu.

## Câu hỏi mở

- Q46.1: Đo `cache:probe` với `gpt-5.6-luna`/`terra` ở hai protocol, rồi chạy lại câu hỏi GSM (T1b) so `usage:report`.
- Q46.2: Một lượt native nối tới 19 item (8 lời gọi + 8 output + reasoning + 2 message); OpenAI tra tối đa 20 điểm kết thúc
  message trước đó. Tài liệu hiện hành: một nhóm tool response liên tiếp tính một ranh giới, output của assistant không tính,
  nên lượt lô lớn vẫn trong tầm tra; chưa đo.
- Q46.3: Org dùng zero data retention: tham chiếu bị từ chối → không trả lại reasoning. Có cần chế độ
  `store: false` + `include: ["reasoning.encrypted_content"]` (lưu ciphertext trong state) không?
- Q46.4: Ghi đè `reasoning_effort` theo org (Spec 033) hay chỉ theo catalog?
- Q46.5: Dung lượng checkpoint tăng theo tổng input; có cần lưu transcript ở bảng riêng theo lượt nếu run dài?
