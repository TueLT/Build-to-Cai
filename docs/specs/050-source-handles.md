# SPEC 050 — Handle nguồn ngắn trong view model (metadata nguồn gọn, cache ổn định)

- Trạng thái: **Draft — Project Lead đồng ý hướng ngày 02/10/2026, chưa duyệt thiết kế, chưa cài đặt.**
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
- **Chú giải** (`sources`): một dòng mỗi nguồn, mỗi nguồn **một lần** trong transcript của run:
  `S7: <citation_ref rút gọn ≤ 60 ký tự> (<provider>)` (~40–80 ký tự). Bỏ bản chép lặp (history 2×, section corpus).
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

- Gán khi nguồn **xuất hiện lần đầu** trong view của bất kỳ run nào thuộc hội thoại: `handle_no = max + 1` dưới khóa dòng
  `conversations` (như `_publish_message`), `INSERT … ON CONFLICT DO NOTHING`; gán lặp là idempotent. Không đánh số lại,
  không xóa. Worker bị fence (Spec 044) gán thừa chỉ để lại số không dùng.
- Khóa là `(source_id, source_version)`: version mới (corpus đổi nội dung, manifest tool đổi) ⇒ handle mới.
- Gán ở lớp context của harness (cùng chỗ có `services`, sau `check`), truyền vào `ModelContext.source_handles`
  (`"<source_id>@<source_version>" → "S7"`, loại khỏi `collect` của kiểm quyền như `transcript`).
- **Run con:** cùng hội thoại nên dùng chung namespace. Kết quả con về cha được render lại từ `ChildResult` trong state
  (SourceRef đủ) và tra handle theo `(source_id, source_version)` — không parse handle từ text; handle con viết trong
  summary vẫn đúng nghĩa ở cha.

### 4. Kiểm citation

- Model cite handle trong `source_refs` của claim/report/payload. Port quy đổi handle → `source_id` (cùng chỗ
  `_resolve_turn_refs`) trước `normalize_claims` và luật evidence hiện có (`checks.py`, `evidence_rules.py`).
- Handle không có trong map của lượt, hoặc có nhưng nguồn không thuộc `known_source_ids` của run (ví dụ nguồn chỉ có trong
  history) = citation không hợp lệ → lượt sửa như hiện nay; **không đoán**. Lượt sửa liệt kê handle cite được.
- `source_id` nguyên văn và bí danh AB-05 vẫn được chấp nhận (transcript cũ, model scripted).
- Kiểm quyền không đổi: requester được kiểm lại ở mỗi lượt trên `SourceRef` đủ; handle không cấp quyền gì.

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

### 8. Tương thích

- `TRANSCRIPT_VERSION` 1 → 2: run đang chạy có transcript cũ dựng lại một lần (mất cache một lần), từ đó dùng handle.
- Hội thoại cũ chưa có handle: gán lười ở run đầu tiên sau khi cài; không backfill. Message cũ giữ `source_refs` đủ.
- Checkpoint/kết quả con ghi trước spec: đã có `SourceRef` đủ trong state nên render được; `GRAPH_VERSION` không đổi.
- Không đổi `contracts/openapi.json`, FE, `SourceRef`.

## Phạm vi file/module

`backend/harness/runtime/{source_handles.py (mới), transcript.py, context_window.py, context_access.py, types.py,
openai_model.py, native_protocol.py, messages.py, checks.py}`, `backend/harness/coordination/graphs.py` (repair notice,
normalize), `backend/persistence/{schema.py, harness_stores.py hoặc store mới cho handle}`,
`backend/migrations/versions/0039_*.py`, test tương ứng. Không sửa `knowledge/router.py` (state giữ nguyên).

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
- Review Q-04 sửa B (không nạp `full_context` cho agent con) và C (effect theo agent); dùng chung prefix giữa agent;
  `prompt_cache_key`.
- Đổi `SourceRef`, API, UI hiển thị citation; handle cấp document trong corpus (corpus hiện có một `SourceRef` cấp corpus).
- `input_refs` dạng `file:<file_id>` của assignment và `sandbox:turn-<n>` giữ nguyên.

## Acceptance criteria

1. Chạy lại S1, S10, S4 trên Template GSM (model thật, trace LangSmith): ký tự thuộc provenance (chú giải + handle + khóa
   provenance còn lại) ≤ ~3% ký tự input mỗi kịch bản. Tham khảo: tổng ký tự input giảm gần mức mô phỏng (−18/−36/−18%).
2. S10: history của A01 ≤ ~10k ký tự mỗi lượt (hôm nay 102.560).
3. Không item input nào gửi provider chứa khóa `content_hash`, `access_ref`, `connection_ref`, `retrieved_at`,
   `source_version`, `query_id`, `index_generation`, `evidence_id`; mỗi nguồn có đúng một dòng chú giải trong transcript.
4. Corpus `full_context`: không `source_ref` theo section; khối corpus giống từng byte giữa hai hội thoại khác nhau.
5. Citation: handle không tồn tại, handle của nguồn ngoài `known_source_ids` (kể cả nguồn chỉ có trong history), claim thiếu
   nguồn → vi phạm, lượt sửa; nguồn bị thu quyền → run chờ quyền như hiện nay, không có dòng chú giải của nguồn đó.
6. Audit: `runs.output` chỉ chứa `source_id` (không handle); `messages.source_refs` của mỗi message agent chứa `SourceRef`
   đủ 9 field cho mọi nguồn đã cite như hôm nay.
7. Handle: cùng `(source_id, source_version)` → cùng handle trong hội thoại qua nhiều request và run con; version mới →
   handle mới; số không bao giờ đổi.
8. Cache: giao lại cùng agent trong cùng hội thoại (S1) có `cached_tokens` ≥ token của system + tools + message ổn định tới
   trước `objective` (~27k, hôm nay 7.629).
9. Transcript v1 → dựng lại một lần (`rebuilds` +1); các test append-only của Spec 046 vẫn qua.

## Verification

Chưa chạy test nào; mọi mục dưới đây là **dự kiến**.

- Unit mới `backend/tests/unit/test_source_handles.py`: render view (khóa bị bỏ, chú giải tất định, mỗi nguồn một lần),
  handle theo `(source_id, version)`, handle lạ không quy đổi.
- Mở rộng `backend/tests/unit/test_context_window.py`: input lượt N+1 bắt đầu bằng nguyên văn lượt N khi có handle;
  `STABLE_KEYS` không có `run_id`; `condense_child` → `uncited_sources`; transcript v1 dựng lại.
- Mở rộng `backend/tests/unit/test_unified_graph.py` (cạnh `test_citation_aliases_skip_ambiguous_and_unknown_ids`) và
  `backend/tests/unit/test_evidence_rules.py`: handle → `source_id` trước kiểm; handle lạ/ngoài cây bị chặn.
- Mở rộng `backend/tests/unit/test_native_protocol.py`, `backend/tests/unit/test_knowledge_router.py` (view corpus một
  dòng nguồn, state không đổi).
- Integration: `backend/tests/integration/test_migrations.py` (0039 lên/xuống), `test_cached_context_access.py` (thu quyền
  vẫn chặn khi view dùng handle), `test_history_file_sources.py` (history có handle; message bị deny không có chú giải),
  `test_green_sm_flow.py` và `test_native_protocol_flow.py` (output/message giữ `SourceRef` đủ, handle ổn định qua run con).
- Lệnh: `npm run test:api`; `npm run db:up`, `npm run db:migrate`, `npm run test:db`.
- Đo: chạy lại S1/S10/S4 với model thật, đọc trace LangSmith và `npm run usage:report -- --org <org>`; `context_breakdown`
  thêm mục provenance. Test scripted chỉ chứng minh hình dạng request, không chứng minh số cache của provider.

## Câu hỏi mở

1. **Vị trí chú giải:** trong message ổn định (khóa `sources`, nối thêm) + đi cùng item kết quả đầu tiên (đề xuất), hay
   một khối chú giải riêng ở message của lượt?
2. **Namespace:** một namespace cho cả hội thoại (đề xuất, không phải viết lại text của con), hay riêng theo agent/run rồi
   ánh xạ khi trả về cha? Riêng theo agent giữ prefix của con độc lập với thứ tự gán của hội thoại.
3. **UI:** model có thể viết `S7` trong summary; giữ nguyên, render thành link nguồn (cần map handle trong API), hay dặn model
   không viết handle trong văn bản?
4. **Nhãn chú giải:** `citation_ref` của nguồn MCP là `source_id` theo lần gọi (`integrations/mcp_gateway.py:483-491`) —
   có nên dùng `tool_id` + args rút gọn để model phân biệt các lần gọi?
5. **Tranh chấp khóa** dòng `conversations` khi nhiều run con song song gán handle cùng lúc: chấp nhận, hay gán theo lô
   một lần trước lượt model?
6. Có cần tiền tố riêng cho nguồn theo loại (`K` corpus, `F` file) để model dễ đọc, hay giữ một dãy `S`?

## Kết quả review

Chưa review.
