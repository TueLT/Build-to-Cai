# SPEC 050 — Handle nguồn ngắn trong view model (metadata nguồn gọn, cache ổn định)

- Trạng thái: **Implemented — cài đặt theo yêu cầu Project Lead ngày 03/10/2026 (mọi câu hỏi mở đã chốt); chưa đo live
  (LangSmith, kịch bản GSM).**
- Issue/PR: chưa có.
- Owner và nhóm phối hợp: chưa phân công.
- Người/ngày phê duyệt: chưa có.
- Finding gốc: [review chất lượng câu trả lời 02/10](../reviews/agent-answer-quality-2026-10-02.md) Q-04 (sửa A, thứ tự
  `STABLE_KEYS`, bỏ `retrieved_at` khỏi view).
- Quyết định nền: [Spec 041](041-context-efficiency.md) (view gọn, state giữ nguyên evidence thô), [Spec 046](046-append-only-model-input.md)
  (input chỉ nối thêm), [Spec 043](043-native-function-calling.md), [Spec 015](015-unified-agent-graph.md) Q15.12 (citation
  của con lọc về nguồn thật), [Spec 040](040-clean-main-conversation.md) (nguồn con trong message), ADR 010 (knowledge),
  [policy decisions](../decisions/policy-framework-decisions.md) (kiểm access trước khi dữ liệu vào context).
- Không đổi: quyền của run = requester ∩ agent ∩ task; kiểm quyền nguồn trước mỗi lượt model; luật evidence/citation;
  `SourceRef` trong state, DB và API; luật history (AGENTS.md). Logic chung cho mọi provider/tool, không gắn Template nào.

## Hiện trạng

Đo 02/10/2026 trên trace LangSmith của run thật (review Q-04): metadata nguồn chiếm **19%** ký tự input ở S1 (1,91M token
vào, 47 lượt model) và **38%** ở S10 (hỏi tiếp). Mô phỏng (viết lại input từng lượt: `source_ref` → id ngắn, bỏ
`retrieved_at`/`content_hash`/`query_id`/`index_generation`, `evidence_id` ngắn): S1 −18%, S10 −36%, S4 −18% ký tự input.

- `SourceRef` có 9 field (`backend/harness/runtime/types.py:20-33`), ~450–600 ký tự mỗi bản (hash 64 hex, locator, id lặp
  ở `source_id`/`citation_ref`/`access_ref`); `Evidence` thêm `evidence_id`, `retrieved_at` (`types.py:90-95`). View gửi
  model là `model_dump` nguyên vẹn: message ổn định (`transcript.py:100-109`), từng kết quả (`transcript.py:112-121`,
  `215-220`), kết quả con (`transcript.py:224-228`).
- **History:** `HistoryMessage.source_refs: list[SourceRef]` (`types.py:879-882`) lấy nguyên `messages.source_refs`
  (`task_services/platform.py:599-605`); trần history chỉ đếm `text` (`platform.py:576-577`, `603-606`), không đếm
  `source_refs`. Message lưu lineage của mọi kết quả con (`persistence/harness_stores.py:151-188`), nên message đề xuất
  và message "Đã chuyển việc…" mang cùng bộ nguồn. S10: history của A01 102.560 ký tự/lượt, text chỉ ~3,7k, còn lại 80
  `source_refs` × ~500 ký tự, chép 2 lần.
  Message dài hơn phần trần còn lại làm vòng lặp `break` (`platform.py:603-604`): một message dài chặn mọi message cũ hơn.
  Mặc định `CAI_CONTEXT_HISTORY_MESSAGES=20`, `CAI_CONTEXT_HISTORY_CHARS=12000` (`.env.example:277-278`).
- **Corpus `full_context`:** `corpus_result` gắn **cùng một** `source_ref` cấp corpus vào từng section và
  `retrieved_at = now()` (`knowledge/router.py:268-280`; `knowledge/documents.py:76-92`). 28 section → 42% của 44.688 ký
  tự corpus là metadata. `retrieve_evidence` cũng ghi `retrieved_at = now()` (`router.py:204-208`).
- **Kết quả con:** `condense_child` giữ nguồn chưa cite dạng stub + `source_ref` đủ (`context_window.py:68-106`, dòng
  84-86); lược kết quả cũ (`_stub`, `context_window.py:163-170`) cũng giữ `source_ref`. 9–27k ký tự mỗi con, report chỉ 2–7k.
- **Cache giữa các run:** `STABLE_KEYS` đặt `run_id` thứ hai (`transcript.py:42-43`), ngay sau system prompt; cùng
  `retrieved_at` của corpus làm giao lại cùng agent chỉ cache 7.629 token thay vì ~27k. Không instructions/tool nào dùng
  `run_id` (`_PAYLOAD_ORDER` đo context đã để `run_id` cuối, `openai_model.py:837-842`); `context_access.py:38-39` dùng
  `context.run_id` của object, không cần nó trong view.
- **Citation:** model cite `source_id` nguyên văn; harness quy đổi bí danh (`evidence_id`, `<id>:<n>`, `call_id`) trước khi
  kiểm (`harness/runtime/checks.py:70-124`, `harness/coordination/graphs.py:1271-1275`); lượt sửa liệt kê `source_id`
  (`harness/runtime/messages.py:71-75`). Port đã có tiền lệ quy đổi ref ngắn `sandbox:turn-<n>` (`openai_model.py:821-829`).
- **Quyền:** `AuthorizedContextModel.check` gom `source_id` từ dump của context (trừ history/transcript) và kiểm
  `source.read`; history kiểm ở mức hội thoại, nguồn bị deny → ghi chú (`context_access.py:30-113`).
- **Lưu trữ:** `messages.source_refs` JSONB (`persistence/schema.py:249`), API `Message.source_refs: list[SourceRef]`
  (`api/schemas/views.py:97`). `conversations` không có cột JSON. Alembic head hiện tại: 0038.

## Đề xuất

Model chỉ thấy **handle ngắn theo hội thoại** (`S7`) và một dòng chú giải mỗi nguồn; bản ghi đủ ở state/DB cho kiểm quyền,
kiểm citation và audit — như Spec 041: chỉ đổi view.

### 1. View model

- Mọi chỗ view đang có `SourceRef` (evidence của tool/knowledge, `metrics_results[].source_refs`, `history[].source_refs`,
  kết quả con, citation tranh luận) thay bằng handle: evidence = `{source: "S7", passage_locator, excerpt}`; danh sách
  nguồn = `["S7", "S9"]`. File đính kèm mang `source: "S4"` thay `source_id`.
- **Chú giải** (`sources`): một dòng mỗi nguồn, mỗi nguồn **một lần** trong transcript của run. Một dãy `S` duy nhất,
  không tiền tố theo loại (Project Lead chốt 03/10/2026). Bỏ bản chép lặp (history 2×, section corpus). Nhãn tất định,
  tối đa 120 ký tự (cắt cuối bằng `…`):
  - Nguồn tool (`mcp`, `sandbox`): `tool_id` + args rút gọn, ví dụ
    `S12: export_tinh_trang_xe(view=vehicle_status_asof, time_to=2026-09-29T06:00)`. Args lấy từ `args` có cấu trúc của lời gọi
    trong state (không dùng chuỗi rút gọn `result_notes`), khóa xếp theo alphabet, giá trị scalar viết nguyên, giá trị lồng thay bằng `…`, mỗi giá trị
    tối đa 40 ký tự (Project Lead chốt 03/10/2026).
  - Nguồn khác: `S7: <citation_ref rút gọn> (<provider>)`; file: tên file.
- Bỏ khỏi view (giữ trong state): `retrieved_at`, `content_hash`, `source_version`, `connection_ref`, `access_ref`,
  `synthetic`, `locator`, `evidence_id`, `query_id`, `index_generation`. `passage_locator` và `excerpt` giữ nguyên.
- Một hàm chung `harness/runtime/source_handles.py` biến JSON đã dump thành view (dùng ở `stable_body`, `_results`, kết quả
  con của `transcript.py` và ở `_payload_body`/`context_breakdown` để đo). Áp **sau** `AuthorizedContextModel.check`; chú
  giải chỉ gồm nguồn có trong context đã kiểm.

### 2. Lưu trữ — cần migration 0039

- `SourceRef` đủ vẫn ở state run (checkpoint), `runs.output`, `assignments.result`, `messages.source_refs` như hiện nay.
- Bảng mới `conversation_source_handles(org_id, conversation_id, handle_no, source_id, source_version, source_ref JSONB,
  created_at)`, unique `(org_id, conversation_id, source_id, source_version)` và `(org_id, conversation_id, handle_no)`,
  FK cùng org tới `conversations`. Chỉ nối thêm; không route API mới.
- **Vì sao cần migration, không dùng cột JSON có sẵn:** `conversations` không có cột JSON; `messages.source_refs` là
  snapshot theo message và thuộc contract API (`SourceRef` strict) — thêm khóa `handle` vào đó đổi contract; state run là
  checkpoint riêng từng run, không chia sẻ giữa run gốc, run con song song và request sau; đánh số suy ra từ thứ tự
  history sẽ đổi số khi cửa sổ 20 message/12k ký tự trượt (`platform.py:576-590`), vi phạm "không đánh số lại".
- **Snapshot cho audit:** port quy đổi handle → `source_id` ngay khi parse output, nên `runs.output` và
  `messages.source_refs` (ghi lúc publish, `harness_stores.py:151-188`) vẫn chứa `source_id`/`SourceRef` đủ. Audit đọc
  message không cần tra bảng handle; bảng handle chỉ phục vụ view.

### 3. Luật handle

- Gán **theo lô một lần trước mỗi lượt model**: mọi nguồn chưa có handle trong context đã kiểm được gán trong một
  transaction (khóa dòng `conversations` một lần như `_publish_message`, số tiếp theo `max + 1`, thứ tự trong lô theo thứ
  tự xuất hiện trong view, `INSERT … ON CONFLICT DO NOTHING`); không khóa theo từng kết quả. Gán lặp là idempotent. Không
  đánh số lại, không xóa. Worker bị fence (Spec 044) gán thừa chỉ để lại số không dùng.
- Khóa là `(source_id, source_version)`: version mới (corpus đổi nội dung, manifest tool đổi) ⇒ handle mới.
- Gán ở lớp context của harness (cùng chỗ có `services`, sau `check`), truyền vào `ModelContext.source_handles`
  (`"<source_id>@<source_version>" → "S7"`, loại khỏi `collect` của kiểm quyền như `transcript`).
- **Một namespace cho cả hội thoại** (Project Lead chốt 03/10/2026): run gốc, run con và request sau dùng chung một dãy;
  không ánh xạ lại, không viết lại text. Kết quả con về cha được render từ `ChildResult` trong state (SourceRef đủ) và tra
  handle theo `(source_id, source_version)` — cùng số con đã thấy.

### 4. Kiểm citation

- Model cite handle trong `source_refs` của claim/report/payload. Port quy đổi handle → `source_id` (cùng chỗ
  `_resolve_turn_refs`) trước `normalize_claims` và luật evidence hiện có (`checks.py`, `evidence_rules.py`).
- Handle không có trong map của lượt, hoặc có nhưng nguồn không thuộc `known_source_ids` của run (ví dụ nguồn chỉ có trong
  history) = citation không hợp lệ → lượt sửa như hiện nay; **không đoán**. Lượt sửa liệt kê handle cite được.
- **Sửa đổi 04/10/2026 (Project Lead, review 03/10 R-04) — thay quy tắc "nguồn chỉ có trong history không cite được" ở
  trên:** report cuối của run có history (run gốc; run con với trí nhớ Spec 055 §5) cite được nguồn trong `source_refs`
  của message history và dòng tóm tắt (Spec 055 §7) còn lại sau bước kiểm lại `source.read` theo requester hiện tại
  (`graphs.citable_source_ids`); message cuối mang `SourceRef` đủ của nguồn đó. Message bị bỏ vì quyền, tin "xem riêng"
  của người khác và hội thoại khác không có trong history nên nguồn của chúng vẫn bị từ chối. Run con cite nguồn history
  thì `SourceRef` đi kèm kết quả trả cha (`ChildResult.history_sources`), cha cite lại được. Đề xuất effect vẫn chỉ cite
  nguồn trong cây run (`known_source_ids`, bản bàn giao dựng lineage từ kết quả tool bền); luật evidence của Template
  ("trong chính run này") không đổi. Instructions dặn model cite handle của câu trả lời trước cho số dùng lại, câu hỏi cần
  dữ liệu mới hoặc khác mốc/phạm vi thì vẫn gọi tool.
- `source_id` nguyên văn và bí danh AB-05 vẫn được chấp nhận (transcript cũ, model scripted).
- Kiểm quyền không đổi: requester được kiểm lại ở mỗi lượt trên `SourceRef` đủ; handle không cấp quyền gì.
- **Handle không vào văn bản cho người đọc** (Project Lead chốt 03/10/2026, phương án c): instructions và mô tả function
  dặn model chỉ đặt handle trong field citation (`source_refs`), không bao giờ viết trong summary, statement, câu hỏi,
  limitation hay nội dung đề xuất. UI giữ cách hiện nguồn hiện nay (`messages.source_refs`), không render handle.
- Model vẫn viết handle trong văn bản: port (cùng bước quy đổi handle) **bỏ** cụm citation dạng ngoặc chỉ gồm handle có
  trong map của lượt — `[S7]`, `(S7)`, `[S7, S9]`, `(S7; S9)` — khỏi mọi field văn bản của output (summary, report, câu
  hỏi, payload đề xuất kể cả `fields` chuỗi của effect tool), rồi ghi cờ `handle_in_text` (số cụm đã bỏ) vào trace
  LangSmith và log; không thêm lượt sửa. Token trần (`S7` không ngoặc) giữ nguyên và chỉ ghi cờ. Lý do: handle không có
  nghĩa với người đọc và không được lọt ra hệ thống ngoài qua effect; nguồn đã có ở `messages.source_refs` nên bỏ cụm
  ngoặc không mất thông tin; lượt sửa tốn thêm một lượt model (đúng vấn đề Q-04); token trần có thể là mã dữ liệu thật
  (mã trạm, mã ca) nên không xóa mù.

### 5. Cache ổn định

- `STABLE_KEYS` mới: `agent_id, knowledge_results, tools, corpora, delegates, effects, members, debate_option, sources,
  history, objective, input_refs, attachments` — **bỏ `run_id`** khỏi view (model không dùng); `sources` là khóa nối thêm
  (`APPEND_KEYS`).
- Render tất định: không timestamp, không id theo request; chú giải theo thứ tự `handle_no`.
- Nguồn mới xuất hiện giữa run: dòng chú giải đi cùng item kết quả đầu tiên chứa nó (append-only, Spec 046).

### 6. Corpus `full_context`

View: `{corpus: "<corpus_id>", sections: [{passage_locator, excerpt}]}` — không `source_ref` theo section. Handle của
corpus nằm trong `sources`, **sau** khối corpus, để byte của khối corpus giống nhau giữa các hội thoại. `corpus_result`
giữ nguyên state; `retrieved_at` không vào view.

### 7. Kết quả con

`condense_child` view: summary, report (citation là handle), evidence của nguồn đã cite (handle + locator + trích), nguồn
chưa cite chỉ còn `uncited_sources: ["S12", …]` (bỏ stub và `source_ref`). Stub lược kết quả cũ (`_stub`) giữ handle.

### 8. Trần history (Project Lead chốt 03/10/2026)

- Trần ký tự history tính **mọi thứ gửi model** của message: `text` + danh sách handle + dòng chú giải lần đầu do message
  đó đưa vào (`platform.py:603-606` hôm nay chỉ đếm `text`).
- Message không vừa phần trần còn lại: **bỏ qua** và thay bằng một dòng ghi chú ngắn (tác giả, số ký tự, "vượt trần
  history, không đưa vào"), rồi **tiếp tục** với message cũ hơn — thay cho `break`. Chọn bỏ qua có ghi chú, không cắt kèm
  "[đã rút gọn]", vì giữ quy tắc hiện hành không cắt giữa một chỉ dẫn/câu trả lời
  (`docs/implementation/basic-conversation-flows.md:10`, `platform.py:604`); ghi chú giữ thứ tự hội thoại để model biết
  có khoảng trống; với trần mới, message mới nhất chỉ bị bỏ khi một mình vượt 40.000 ký tự.
- Mặc định mới: `CAI_CONTEXT_HISTORY_MESSAGES` 20 → 40, `CAI_CONTEXT_HISTORY_CHARS` 12000 → 40000 (code, `.env.example`,
  `docker-compose.container-local.yml`, bảng cấu hình trong `docs/implementation/platform-core.md`).
- Kiểm quyền nguồn của history (`platform.py:598-602`, `context_access.py:96-113`) không đổi.

### 9. Tương thích

- `TRANSCRIPT_VERSION` 1 → 2: run đang chạy có transcript cũ dựng lại một lần (mất cache một lần), từ đó dùng handle.
- Hội thoại cũ chưa có handle: gán lười ở run đầu tiên sau khi cài; không backfill. Message cũ giữ `source_refs` đủ.
- Checkpoint/kết quả con ghi trước spec: đã có `SourceRef` đủ trong state nên render được; `GRAPH_VERSION` không đổi.
- Không đổi `contracts/openapi.json`, FE, `SourceRef`.

## Phạm vi file/module

`backend/harness/runtime/{source_handles.py (mới), transcript.py, context_window.py, context_access.py, types.py,
openai_model.py, native_protocol.py, messages.py, checks.py}`, `backend/harness/coordination/graphs.py` (repair notice,
normalize), `backend/persistence/{schema.py, harness_stores.py hoặc store mới cho handle}`,
`backend/migrations/versions/0039_*.py`, `backend/task_services/platform.py` (trần history), `.env.example`,
`docker-compose.container-local.yml`, `docs/implementation/{platform-core.md, basic-conversation-flows.md}` (mặc định và
luật history), test tương ứng. Không sửa `knowledge/router.py` (state giữ nguyên).

## Chuẩn ngành (đã tra cứu)

- Anthropic Citations API: citation trả về là object có cấu trúc (chỉ số document + vị trí ký tự); "`cited_text` … does not
  count toward output tokens. When passed back in subsequent conversation turns, `cited_text` is also not counted toward
  input tokens" ([docs](https://platform.claude.com/docs/en/build-with-claude/citations)).
- Anthropic `search_result` block: `source` là "Source URL or identifier" — id của ứng dụng, tra ở server
  ([docs](https://platform.claude.com/docs/en/build-with-claude/search-results)).
- OpenAI Responses `file_search`: annotation `file_citation` chỉ mang `file_id`, `filename`, `index`; metadata do ứng dụng
  tự tra ([docs](https://developers.openai.com/api/docs/guides/tools-file-search)).
- Azure OpenAI Assistants file search: mẫu thay mỗi marker annotation trong text bằng `[index]`, tra `file_id` → tên file ở
  server ([docs](https://learn.microsoft.com/en-us/azure/foundry-classic/openai/how-to/file-search)).
- Gemini/Vertex grounding: `groundingSupports` + `groundingChunkIndices` nằm trên candidate của response (suy luận: không
  gửi lại trong content) ([docs](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/reference/rest/v1/GroundingMetadata)).
- Anthropic multi-agent research system (13/06/2025): subagent "store their work in external systems, then pass lightweight
  references back to the coordinator" ([bài](https://www.anthropic.com/engineering/multi-agent-research-system)); context
  engineering (29/09/2025): "lightweight identifiers… dynamically load data into context at runtime"
  ([bài](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)).
- Anthropic context editing: client giữ đủ history gốc; xóa làm mất cache nên xóa theo đợt lớn
  ([docs](https://platform.claude.com/docs/en/build-with-claude/context-editing)) — ở đây: state giữ bản đủ, view đổi một
  lần (bump transcript).
- OpenTelemetry GenAI: nội dung lưu ngoài, span chỉ giữ `messages_ref`
  ([docs](https://docs.cloud.google.com/trace/docs/collect-view-multimodal-prompts-responses)).

## Ngoài phạm vi

- Q-09: cho cite nguồn của message trước trong cùng hội thoại (handle history vẫn bị từ chối như `source_id` hôm nay).
  Đã chốt 04/10/2026: cite được — xem sửa đổi ở §4.
- Review Q-04 sửa B (không nạp `full_context` cho agent con) và C (effect theo agent); dùng chung prefix giữa agent;
  `prompt_cache_key`.
- Đổi `SourceRef`, API, UI hiển thị citation; handle cấp document trong corpus (corpus hiện có một `SourceRef` cấp corpus).
- `input_refs` dạng `file:<file_id>` của assignment và `sandbox:turn-<n>` giữ nguyên.
- Nén (compaction) các lượt đã ra khỏi cửa sổ history: spec riêng, đang thảo luận. Spec này chỉ đổi cách đếm trần, cách xử
  lý message dài và giá trị mặc định.

## Acceptance criteria

1. Chạy lại S1, S10, S4 trên Template GSM (model thật, trace LangSmith): ký tự thuộc provenance (chú giải + handle + khóa
   provenance còn lại) ≤ ~3% ký tự input mỗi kịch bản. Tham khảo: tổng ký tự input giảm gần mức mô phỏng (−18/−36/−18%).
2. S10: history của A01 ≤ ~10k ký tự mỗi lượt (hôm nay 102.560), đo theo cách đếm mới (text + handle + chú giải).
3. Không item input nào gửi provider chứa khóa `content_hash`, `access_ref`, `connection_ref`, `retrieved_at`,
   `source_version`, `query_id`, `index_generation`, `evidence_id`; mỗi nguồn có đúng một dòng chú giải trong transcript.
4. Corpus `full_context`: không `source_ref` theo section; khối corpus giống từng byte giữa hai hội thoại khác nhau.
5. Citation: handle không tồn tại, handle của nguồn ngoài `known_source_ids` (kể cả nguồn chỉ có trong history), claim thiếu
   nguồn → vi phạm, lượt sửa; nguồn bị thu quyền → run chờ quyền như hiện nay, không có dòng chú giải của nguồn đó.
   (Sửa đổi 04/10/2026: nguồn history còn lại sau kiểm quyền cite được trong report cuối — §4.)
6. Audit: `runs.output` chỉ chứa `source_id` (không handle); `messages.source_refs` của mỗi message agent chứa `SourceRef`
   đủ 9 field cho mọi nguồn đã cite như hôm nay.
7. Handle: cùng `(source_id, source_version)` → cùng handle trong hội thoại qua nhiều request và run con; version mới →
   handle mới; số không bao giờ đổi.
8. Cache: giao lại cùng agent trong cùng hội thoại (S1) có `cached_tokens` ≥ token của system + tools + message ổn định tới
   trước `objective` (~27k, hôm nay 7.629).
9. Transcript v1 → dựng lại một lần (`rebuilds` +1); các test append-only của Spec 046 vẫn qua.
10. Handle không bao giờ hiện trong `messages.text`, câu hỏi, phiếu duyệt hay payload effect gửi ra ngoài: model scripted
    viết `[S7]`, `(S7; S9)` trong summary/statement/payload → text lưu không còn cụm đó, `source_refs` vẫn đủ, trace có cờ
    `handle_in_text`, không thêm lượt model; token `S7` không ngoặc giữ nguyên và có cờ.
11. Nhãn nguồn tool tất định (cùng args → cùng chuỗi byte, khóa theo alphabet), ≤ 120 ký tự.
12. Gán handle: mỗi lượt model tối đa một transaction gán; run con song song cùng hội thoại không sinh trùng số.
13. History: trần đếm text + handle + chú giải; message vượt phần trần còn lại được thay bằng ghi chú và vòng lặp tiếp tục với
    message cũ hơn (không `break`); không message nào bị cắt giữa nội dung; mặc định 40 message / 40.000 ký tự.

## Verification

Chưa chạy test nào; mọi mục dưới đây là **dự kiến**.

- Unit mới `backend/tests/unit/test_source_handles.py`: render view (khóa bị bỏ, chú giải tất định, mỗi nguồn một lần),
  handle theo `(source_id, version)`, handle lạ không quy đổi, nhãn tool tất định/giới hạn độ dài, bỏ cụm handle trong
  văn bản (ngoặc bị bỏ, token trần giữ, cờ ghi).
- Mở rộng `backend/tests/unit/test_context_window.py`: input lượt N+1 bắt đầu bằng nguyên văn lượt N khi có handle;
  `STABLE_KEYS` không có `run_id`; `condense_child` → `uncited_sources`; transcript v1 dựng lại.
- Mở rộng `backend/tests/unit/test_unified_graph.py` (cạnh `test_citation_aliases_skip_ambiguous_and_unknown_ids`) và
  `backend/tests/unit/test_evidence_rules.py`: handle → `source_id` trước kiểm; handle lạ/ngoài cây bị chặn.
- Mở rộng `backend/tests/unit/test_native_protocol.py`, `backend/tests/unit/test_knowledge_router.py` (view corpus một
  dòng nguồn, state không đổi).
- Integration: `backend/tests/integration/test_migrations.py` (0039 lên/xuống), `test_cached_context_access.py` (thu quyền
  vẫn chặn khi view dùng handle), `test_history_file_sources.py` (history có handle; message bị deny không có chú giải),
  `test_green_sm_flow.py` và `test_native_protocol_flow.py` (output/message giữ `SourceRef` đủ, handle ổn định qua run con,
  `messages.text` không có handle), `test_api_conversations_and_replies.py` (trần history: đếm đủ, message dài thành ghi
  chú, không `break`), test gán theo lô với hai run con song song (file đặt cạnh `test_migrations.py`, tên chốt khi cài).
- Lệnh: `npm run test:api`; `npm run db:up`, `npm run db:migrate`, `npm run test:db`.
- Đo: chạy lại S1/S10/S4 với model thật, đọc trace LangSmith và `npm run usage:report -- --org <org>`; `context_breakdown`
  thêm mục provenance. Test scripted chỉ chứng minh hình dạng request, không chứng minh số cache của provider.

## Câu hỏi mở

Không còn. Project Lead chốt 03/10/2026: chú giải nằm trong message ổn định (khóa `sources`, nối thêm, đi cùng item kết quả
đầu tiên chứa nguồn đó) — giữ prefix cache; cùng các mục đã chốt trước: namespace một cho cả hội thoại (§3); handle không
vào văn bản cho người đọc (§4); nhãn tool = `tool_id` + args rút gọn (§1); gán theo lô trước mỗi lượt model (§3); một dãy
`S`, không tiền tố (§1); trần history (§8).

## Kết quả review

Chưa review.

## Sửa đổi 04/10/2026 — nguồn của câu trả lời dạng cây hai cấp cho người đọc

Project Lead duyệt 04/10/2026. Hiện trạng: câu trả lời của A01 liệt kê phẳng nguồn của con (1 lần describe, 4 lần
export, 6 lần chạy code, 1 tài liệu), mọi `title` rỗng, báo cáo của con không phải một nguồn. Mục "Không đổi `SourceRef`,
API, UI" ở trên **chỉ còn đúng cho view gửi model và SourceRef trong state/kiểm quyền**; `SourceRef` của API thêm phần
hiển thị (tùy chọn, tương thích ngược):

- `title`: tên đọc được, không chứa ID. Dữ liệu: tên bảng/tool theo Template + giá trị phạm vi trong args của lời gọi + mốc
  dữ liệu kết quả trả (`data_as_of`/`as_of`, ở gốc hoặc `meta`), ví dụ "Trạng thái xe · KV02 · 06:00 29/09/2026"; tài liệu:
  tên corpus (mệnh đề đầu của `description`) + mục khi run chỉ đọc một mục; phép tính: "Phép tính trên <tiêu đề đầu vào>";
  báo cáo: "Báo cáo của <tên agent>"; file đính kèm: tên file. Không dựng được → None.
- `source_kind`: `document` | `data` | `calculation` (sandbox) | `lookup` (tra cứu cấu trúc, web ẩn) | `agent_report`.
- `derived_from`: source_id nguồn này dựa trên — phép tính → đầu vào (`sandbox_locator_inputs`); báo cáo → nguồn con đã
  cite, rồi nguồn khác của con không nằm dưới một phép tính (lineage giữ đủ, không nổi lên cấp đầu).
- Báo cáo của agent con: `source_id = report:<assignment_id>`, `provider = "agent"` (thêm vào `SourceProvider`), kèm
  `agent_id`, `assignment_id`, `message_id` (= `msg:<run con>:final`, web mở luồng việc).
- Tin trả lời của cha: nguồn tự dẫn + một báo cáo mỗi agent con đã làm + mọi nguồn với tới qua `derived_from` (danh sách
  phẳng; web dựng cây: cấp đầu = ref không nằm trong `derived_from` của ref nào). Tin kết quả của con mang nguồn nó cite
  (có loại/tiêu đề) — trước đây thường rỗng.

**Cấu hình (Template, không ở core):** `tools.yaml` thêm `source` tùy chọn cho mỗi tool connector
(`kind: data|document|lookup`, `title`, `name_arg` + `value_titles` = tên bảng theo giá trị arg, `scope_args`); không khai
→ mệnh đề đầu của `description`, rồi tên mục danh mục connector. Chữ của GSM nằm ở `templates/green_sm_fleet/tools.yaml`.

**Cài đặt:** `harness/runtime/source_views.py` dựng phần hiển thị ở node `complete` (có args lời gọi và metadata kết quả)
→ `runs.output.source_views` → `PgRunStore._publish_message` ghi vào `messages.source_refs` (lineage còn lại giữ nguyên,
loại mặc định theo provider). Không migration. Tin cũ, tin chờ duyệt/chờ quyền: không tiêu đề (loại mặc định theo provider).

**Quyền không đổi:** requester ∩ agent ∩ task. Nút báo cáo không có grant: mọi chỗ kiểm `source.read` (đọc tin, history,
"xem riêng" của phòng, chia sẻ) bỏ qua nó và kiểm các nguồn thật cùng danh sách — người xem đọc được báo cáo khi đọc được
mọi nguồn của tin (luật ẩn/xem riêng như cũ). History gửi model chỉ nhận SourceRef thuần (`domain.sources.evidence_refs`:
bỏ nút báo cáo và field hiển thị); handle, citation, `known_source_ids` (R-04) không đổi.

Test: `tests/unit/test_source_views.py`, `tests/integration/test_source_tree_flow.py`, bổ sung
`test_green_sm_flow.py::test_native_protocol_parallel_tools_sandbox_whole_run_append_only_and_citations`.
