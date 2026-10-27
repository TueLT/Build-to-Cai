# SPEC 053 — Corpus dạng mục lục (`outline`): thẻ tham chiếu luôn trong context, đọc section khi cần

> Tên tool đổi theo [Spec 063](063-tools-skills-naming-and-capabilities.md): `retrieve_evidence(section_refs)` → `knowledge_read`, tìm theo query → `knowledge_search`.

- **Legacy** — kho tri thức đã tháo khỏi sản phẩm theo [Spec 176](176-knowledge-maps-replace-knowledge-bases.md): agent không còn `knowledge_search` / `knowledge_read`, Template không nạp `corpora.yaml`; code và bảng giữ lại để tham khảo.
- Trạng thái: **Implemented — cài đặt theo yêu cầu Project Lead ngày 03/10/2026 (mọi câu hỏi mở đã chốt); chưa đo live
  (LangSmith, kịch bản GSM).**
- Issue/PR: chưa có.
- Owner và nhóm phối hợp: platform (knowledge, harness); team AI (nội dung Template GSM, eval câu hỏi quy định).
- Người/ngày phê duyệt: Project Lead, 03/10/2026 (hướng "reference card" thay cho nạp nguyên văn hoặc index).
- Quyết định nền: [ADR 010](../decisions/010-knowledge-retrieval-strategies.md) (chiến lược truy xuất theo corpus, §5 đo
  trước khi cải tiến, §8 giới hạn `full_context`, §10 locator theo heading), [Spec 041](041-context-efficiency.md),
  [Spec 046](046-append-only-model-input.md) (input chỉ nối thêm), [Spec 050](050-source-handles.md) (handle nguồn — độc
  lập, tương thích), review [Q-04](../reviews/agent-answer-quality-2026-10-02.md).

## Hiện trạng

- `Corpus.strategy` chỉ có `full_context | indexed` (`backend/template/model.py:240`). `full_context` được
  `FullContextLoader.load` nạp đầu run cho mọi agent bind corpus (`backend/knowledge/router.py:228-250`); `corpus_result`
  tách theo section, mỗi section một `Evidence` mang **cùng** `source_ref` và `retrieved_at=now()`
  (`router.py:255-285`).
- Transcript đặt corpus `full_context` vào message ổn định đầu run (`backend/harness/runtime/transcript.py` `stable_body`;
  `openai_model.py:854-856` cho protocol decision). Quy tắc mô tả `full_context` cho model ở
  `native_protocol.py:919` và `openai_model.py:681`.
- `retrieve_evidence` chỉ tìm trên corpus `indexed` (`router.py:75`); hỏi corpus `full_context` trả limitation "đã có
  nguyên văn trong context" (`router.py:97-99`). Tham số tool: `query`, `corpus_refs`, `filter_refs`
  (`native_protocol.py:82-85`).
- Template GSM: `gsm-quy-dinh-chung` (2 Docs: định nghĩa KPI/ca vận hành, định nghĩa trạng thái xe) là `full_context`,
  `max_tokens: 12000` (`templates/green_sm_fleet/corpora.yaml:31-38`), bind cho A01–A04; chỉ dẫn agent ghi "đã nạp sẵn vào
  context" (`agents/gsm-*.yaml`).

**Đo 02/10/2026 (trace LangSmith, review Q-04):**

- Corpus này 44.688 ký tự ≈ 17k token mỗi lượt model của mọi agent (28 section; text 25.707 ký tự, 42% còn lại là
  metadata lặp). Chiếm 41% input của S1 (1,91M token, 47 lượt), 33% của S10.
- Sàn mỗi lượt của agent con ≈ 27k token, trong đó corpus 17k.
- Trong S1, S10, S4 các agent con chỉ cite corpus này **2 lần** (A02, S1); skill đã chứa công thức cần dùng.
- Mục lục 28 section (đường dẫn heading) = 1.893 ký tự ≈ 730 token. Section dài 550–2.045 ký tự (TB 918).

## Mục tiêu

Agent thấy **toàn bộ những gì corpus có** (không mất dữ liệu vì không biết để hỏi, khác `indexed`) nhưng chỉ trả token cho
section thật sự dùng (khác `full_context`). Không dùng embedding, không xếp hạng: model chọn section theo mục lục, platform
trả nguyên văn đúng section.

## Đề xuất

### 1. Chiến lược `outline` (Template)

```yaml
- corpus_id: gsm-quy-dinh-chung
  strategy: outline
  max_tokens: 12000      # trần cỡ corpus như full_context (ADR 010 §8): vượt = lỗi khi nạp, không tự cắt
  readers: [...]
```

- `strategy: Literal["full_context", "indexed", "outline"]`. `outline` cần `max_tokens` (trần tổng cỡ tài liệu, cùng
  ý nghĩa và cùng mức tối đa platform như `full_context`); không nhận `top_k`/`min_similarity`; không hỗ trợ
  `requires_approval` (như `full_context`, validate báo lỗi).
- Nguồn đọc tài liệu giống `full_context` (`documents_for`, connector Drive): không ingest, không index.

### 2. Thẻ mục lục nạp đầu run

`OutlineLoader` (cùng chỗ `FullContextLoader`, cùng kiểm `corpus_permitted` trước khi nạp — không được phép thì không nạp,
không lộ metadata) đọc tài liệu, tách section bằng `split_sections` (locator duy nhất, ADR 010 §10) và dựng một
`KnowledgeResult(strategy="outline")` gồm:

- `outline`: danh sách mục `{section_ref, document, path, chars}` theo thứ tự tài liệu rồi section; `section_ref` =
  `<corpus_id>#<n>` (n đánh từ 1 theo thứ tự đó, ổn định trong một `source_version`).
- **Một** `source_ref` cho cả corpus (không lặp theo section), `index_generation = source_version`.
- **Không** có `retrieved_at`, `query_id` thay đổi theo run trong phần gửi model: thẻ phải giống từng byte giữa các run
  cùng phiên bản tài liệu để prompt cache dùng được (Spec 046). Thời điểm đọc vẫn ghi ở state/trace.
- Không có `excerpt`. Cỡ thẻ ước lượng ~25 token/section.

Thẻ nằm trong message ổn định ở vị trí của `full_context` (`STABLE_KEYS.knowledge_results`), cạnh các corpus
`full_context` khác.

### 3. Đọc section: `retrieve_evidence` thêm `section_refs`

- Thêm tham số `section_refs: list[str]` (rỗng = hành vi cũ). Khi có `section_refs`: platform trả **nguyên văn** từng
  section (cùng định dạng `Evidence` như `full_context`: `passage_locator`, `excerpt` có tiền tố tiêu đề + đường dẫn
  heading), **không** embed, không tìm, không rerank; `query` không bắt buộc (chuỗi rỗng hợp lệ).
- Kiểm quyền như `indexed`: corpus phải bind cho agent, `corpus_permitted` theo scope của run (requester ∩ agent ∩ task);
  sai thì `denied`, không lộ nội dung. Ref không có trong thẻ → `status="error"` với limitation nêu ref sai; không đoán.
- Trần mỗi lời gọi: tối đa `CAI_OUTLINE_MAX_SECTIONS_PER_CALL` section (env, có validation theo ADR 007; mặc định 6).
- Phiên bản: platform đọc lại tài liệu; nếu `source_version` khác phiên bản của thẻ trong run → vẫn trả section theo
  locator nếu còn, kèm limitation "tài liệu đã đổi so với mục lục đầu run"; locator không còn → error. Không dựng lại
  thẻ giữa run (giữ cache).
- Kết quả là kết quả tool thường: đi theo transcript append-only, được lược theo đợt như kết quả khác (Spec 041), cite được
  như evidence `indexed`.
- `retrieve_evidence` có `query` mà không có `section_refs` trên corpus `outline` → giữ hành vi hiện tại cho
  `full_context` (limitation hướng dẫn dùng `section_refs` theo mục lục).

### 4. Chỉ dẫn model (platform, chung mọi Template)

Bổ sung quy tắc ở `native_rules`/instructions: "knowledge_results có strategy=outline là **mục lục** corpus, chưa có nội
dung. Cần định nghĩa, ngưỡng, quy tắc trong corpus đó thì gọi `retrieve_evidence` với `section_refs` từ mục lục trước khi
dùng hoặc cite; không suy ra nội dung từ tên section." Câu chỉ xuất hiện khi agent có corpus `outline` (điều kiện ổn định
trong run, Spec 046).

### 5. Template GSM

- `gsm-quy-dinh-chung`: `strategy: outline` (giữ `max_tokens: 12000`, `readers`).
- Bỏ câu "đã nạp sẵn vào context" trong `agents/gsm-*.yaml`; thay bằng "mục lục quy định chung có sẵn; đọc section liên
  quan trước khi nêu định nghĩa/ngưỡng". Không thêm nội dung quy định vào Template (Spec 032).

## Chuẩn ngành (đã tra cứu)

- Anthropic Agent Skills — progressive disclosure: metadata (~100 token/skill) luôn nạp, nội dung chỉ nạp khi dùng, file
  tham chiếu không tốn token tới khi đọc
  ([docs](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview)).
- Anthropic "Effective context engineering for AI agents" (29/09/2025): giữ định danh nhẹ, nạp dữ liệu "just in time" bằng
  tool; chiến lược lai — một phần nạp trước, phần còn lại khi cần
  ([link](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)).
- Microsoft Copilot Studio: instructions tối đa 8.000 ký tự, tài liệu đi qua knowledge source truy xuất khi cần
  ([quotas](https://learn.microsoft.com/en-us/microsoft-copilot-studio/requirements-quotas)); Codex `AGENTS.md` có trần
  `project_doc_max_bytes` 32 KiB ([docs](https://developers.openai.com/codex/guides/agents-md)).
- Chroma "Context rot" (07/2025): độ chính xác giảm khi input dài ra, kể cả tác vụ đơn giản
  ([link](https://trychroma.com/research/context-rot)). τ²-bench đặt nguyên policy vào prompt nhưng policy chỉ ~1,5–5,5k
  token; corpus này ~10k token text, gửi cho 4 agent.
- Ngược lại: Anthropic Contextual Retrieval — knowledge base < 200k token có thể nạp nguyên văn khi dùng prompt caching
  ([link](https://www.anthropic.com/news/contextual-retrieval)); `full_context` vẫn giữ cho corpus nhỏ, luôn cần.

## Ngoài phạm vi

- Thẻ schema cho view dữ liệu MCP (thay các lời gọi `describe`) — đề xuất riêng, cần quyết định của Project Lead.
- Tóm tắt section bằng LLM trong thẻ; tìm kiếm trong corpus `outline` (cần thì dùng `indexed`).
- Đổi metadata nguồn sang handle (Spec 050); đổi `full_context` hiện có.

## Phạm vi file/module

`backend/template/model.py`, `backend/template/validate.py`, `backend/knowledge/router.py` (loader + đọc section),
`backend/harness/runtime/types.py` (field `outline`, `section_refs`), `backend/harness/runtime/native_protocol.py`,
`backend/harness/runtime/openai_model.py`, `backend/harness/runtime/transcript.py`, `backend/harness/coordination/runner.py`
(nối loader), tool schema/contract nếu tool args xuất ra `contracts/` (chạy `export_contracts --check`),
`templates/green_sm_fleet/corpora.yaml`, `templates/green_sm_fleet/agents/gsm-*.yaml`, test tương ứng dưới
`backend/tests/`, docs `docs/implementation/` mô tả knowledge nếu có mục chiến lược corpus.

## Acceptance criteria

1. Template validate: `outline` cần `max_tokens`; từ chối `top_k`, `min_similarity`, `requires_approval`.
2. Agent bind corpus `outline` nhận thẻ mục lục (không `excerpt`) ở message ổn định; hai run cùng agent, cùng phiên bản tài
   liệu → phần thẻ giống từng byte (không `retrieved_at`/id theo run).
3. Agent không được phép corpus (scope/readers) → không có thẻ, `section_refs` trả `denied`, không lộ tên section.
4. `retrieve_evidence(section_refs=[...])` trả nguyên văn đúng section, không gọi embedder/reranker; ref lạ → error; vượt
   trần section mỗi lời gọi → error rõ ràng.
5. Evidence section cite được và qua luật evidence/citation như `indexed`.
6. Corpus vượt `max_tokens` → lỗi nạp như `full_context`, không tự cắt.
7. Template GSM (đo lại bằng trace, cùng kịch bản S1/S4/S10 và đồng hồ dữ liệu 29/09 06:10): lượt đầu của agent con giảm từ
   ~27k xuống ≤ ~12k token; tổng input mỗi yêu cầu giảm ≥ 25% so với số đo 02/10.
8. Câu hỏi quy định (ít nhất 8 câu, mỗi câu có section đúng biết trước, gồm định nghĩa trạng thái xe, công thức tỷ lệ sẵn
   sàng, ngưỡng cảnh báo, ca vận hành): agent mở đúng section và trả lời đúng ở số câu ≥ baseline `full_context` chạy
   cùng bộ câu (ADR 010 §5). Không đạt thì giữ `full_context` cho corpus này và báo kết quả.

## Verification

Dự kiến (chưa chạy):

- Unit: validate Template (`backend/tests/unit/` test model/validate Template), loader thẻ + đọc section (test knowledge
  router), transcript ổn định từng byte, tool schema `section_refs`.
- Integration: `npm run test:db` — đọc section qua kiểm quyền với Postgres; run agent scripted dùng `section_refs`.
- `npm run test:api`, `npm test`, `npm run build`; `export_contracts --check` nếu contract đổi.
- Live: seed lại Template GSM, chạy S1/S4/S10 và bộ câu quy định với model thật; số đo từ LangSmith (script trace trong
  phiên review).

## Câu hỏi mở

1. Có cần tách thẻ theo agent (agent chỉ thấy section liên quan miền mình) không? Đề xuất: chưa — thẻ 730 token, giữ đủ để
   agent biết mọi thứ tồn tại.
2. Có cho Template ghi một dòng mô tả mỗi section (lấy từ đoạn đầu section) để model chọn đúng hơn không? Đề xuất: chỉ làm
   nếu bộ câu ở tiêu chí 8 cho thấy chọn sai section.
