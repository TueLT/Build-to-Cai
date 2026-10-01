# SPEC 041 — Dùng context hiệu quả: kết quả con cô đọng, lược kết quả tool cũ, prefix ổn định cho prompt cache, token cache trong ngân sách

- Trạng thái: **Draft (đã cài đặt, chờ Project Lead duyệt)**.
- Nhánh: chưa tạo.
- Quyết định nền: [Spec 036](036-run-budgets.md) (ngân sách token; Q36.8 token cache tính đủ), [Spec 037](037-agent-threads.md)
  §3 (agent cha nhận kết quả con chỉ qua `ChildResult`), [Spec 038](038-langsmith-tracing.md) (chi tiết debug ở
  LangSmith), [Spec 015](015-unified-agent-graph.md) Q15.12 (citation của con lọc về nguồn thật của cây con),
  [Spec 024](024-agent-code-sandbox.md) (sandbox), [Spec 004](004-api-events.md) (`outcome_kind`, contract Runtime ↔
  Coordination), ADR 007 (thông số từ env, có validate).
- Quyết định của Project Lead áp vào spec này: bảng usage chỉ lưu **con số**; không thêm kho lưu prompt/input/output
  model/payload tool cục bộ (chi tiết ở LangSmith). Giao thức quyết định của model (`_Decision`) **không đổi** ở spec
  này — đổi sang function calling gốc là việc của spec 043.

## Vấn đề

Project Lead: "hết token quá sớm, dùng không hiệu quả". Yêu cầu thật: lập lịch bảo dưỡng KV01 (4 điểm) cho một tuần.
Cả cây dùng hết 1,2M/1,2M token trong 37 lượt (07:41). Số liệu `run_usage` (DB local, cây gần nhất):

| Agent | Lượt | Token vào | Mỗi lượt | Kết quả |
| --- | --- | --- | --- | --- |
| A01 gsm-quan-ly-doi-xe | 3 | 252 864 | **84 288** | một phần `budget_exhausted` |
| A04 gsm-nhu-cau-khu-vuc | 14 | 456 219 | 32 587 | một phần `budget_exhausted` (`run_tokens`) |
| A03 gsm-ha-tang-sac | 9 | 254 248 | 28 250 | một phần `model_output_invalid` |
| A02 gsm-tinh-trang-xe | 2 | 51 340 | 25 670 | `failed` — model tự trả failure với mã bịa `TOOL_RESULT_NOT_AVAILABLE` |
| A02 (giao lại) | 9 | 260 733 | 28 970 | một phần `budget_exhausted` (`tree_tokens`) |

### Đo context theo thành phần

Script đo (chỉ đọc DB, không lưu nội dung) dựng lại context của **từng lượt model** từ checkpoint của từng run trong cây
(`_base_context` + danh mục tool đã pin + instructions/skill từ snapshot) rồi đếm ký tự theo thành phần của request
(schema structured output, instructions, context JSON). 31/37 lượt dựng lại được (lượt sửa output và lượt cuối chạy
trong cùng node nên không có checkpoint riêng). Tỷ lệ đo được: 1,9–2,7 ký tự/token (JSON tiếng Việt), trung bình ~2,15.

| Thành phần (tổng 31 lượt) | Ký tự | Tỷ trọng | Nhận xét |
| --- | --- | --- | --- |
| Corpus `full_context` (tài liệu nạp sẵn) | 1 031 799 | 38% | 32–37k ký tự mỗi lượt của **mọi** agent; ổn định → hợp prompt cache |
| Evidence thô của kết quả con (trong context A01) | 458 199 | 17% | 202k → 256k ký tự mỗi lượt tổng hợp của A01: kết quả tool + **corpus của từng con** |
| Kết quả tool của chính run | 394 271 | 14% | Lớn dần mỗi lượt: A04 từ 5,5k lên 69k (một `sheets_read_rendered` 35k) |
| Schema structured output (`_Decision`) | 382 540 | 14% | 12,3k ký tự mỗi lượt; ổn định (spec 043 sẽ đổi) |
| Danh mục tool, skill, instructions agent, instructions platform | 429 019 | 16% | Ổn định trong run |
| Objective, dòng ngân sách, phần cô đọng của kết quả con, khác | 42 947 | 2% | |

Xác nhận các nghi vấn:

1. **Context run cha phình (đúng, lớn nhất cho A01):** mỗi `ChildResult` mang evidence thô của cả nhánh — kết quả tool
   (describe ~5–8k, export, sandbox, Sheet), và cả corpus `full_context` mà run con nạp đầu run (25k ký tự corpus
   quy định chung lặp lại một lần cho mỗi con, dù A01 đã có corpus đó). Phần summary + citation chỉ 2,5–3,6k ký tự.
2. **Mỗi lượt gửi lại mọi kết quả tool trước đó (đúng):** tool_results của A04 tăng từ 5,5k lên 69k ký tự. Nhưng phần
   cố định (corpus + schema + instructions + skill + tool ≈ 58–64k ký tự ≈ 25–30k token) lớn hơn phần tăng ở hầu hết
   lượt; phần này lặp lại nguyên văn → prompt cache.
3. **Tra lại danh mục (đúng):** objective của A01 đã ghi "KV01 (4 điểm)" nhưng prompt A02–A04 bảo "tra các điểm của khu
   vực trong Sheet geo; khác geo thì theo geo" nên mỗi agent tìm và đọc lại Sheet danh mục (drive_search,
   sheets_outline, sheets_read_rendered).
4. **Token cache tính đủ (đúng):** Spec 036 tính `input_tokens` (gồm phần cache) với trọng số 1. Với bố cục hiện tại,
   72% ký tự request trùng nguyên văn phần đầu của request lượt trước trong cùng run (ước lượng trên đây; con số cache
   thật chưa được lưu), trong khi provider tính token đọc cache 0,1× (GPT-5.6).
5. **Lượt phí (ghi nhận, không sửa ở đây):** 6 lượt sửa output/lượt cuối, một run con `failed` vì model tự khai lỗi,
   lời gọi code giữ chỗ — thuộc spec 043 (function calling gốc).

## Mục tiêu

1. Run cha nhận kết quả con **cô đọng**: summary, report (claim, số liệu, công thức, nguồn, hạn chế), citation, trích
   ngắn của nguồn con đã cite; không nhận evidence thô. Evidence thô vẫn ở run con và trong kết quả lưu bền, nên kiểm
   citation, quyền nguồn, lineage và trao đổi giữa agent (Spec 037/040) không đổi.
2. Kết quả tool cũ đã dùng được **lược** thành một dòng (giữ `source_id`) khi kết quả tool chiếm nhiều chỗ; vẫn cite được.
3. Request có **prefix ổn định** (phần không đổi trước, phần đổi theo lượt sau) để prompt cache của provider dùng lại.
4. Ngân sách token tính **token cache với trọng số** cấu hình được, gần với chi phí thật; lưu token cache riêng
   (`run_usage`, `run_tree_budgets`) và hiện trong `usage:report`.
5. Template `green_sm_fleet`: agent chuyên môn dùng mã phạm vi đã xác nhận trong objective, không tra lại danh mục.

## Ngoài phạm vi

- Đổi giao thức quyết định của model, gộp lượt, sửa lượt phí (spec 043).
- Compaction bằng model (tóm tắt history/kết quả bằng một lượt model riêng), bộ nhớ/ghi chú của agent giữa các lượt.
- Đổi chiến lược corpus (`full_context` ↔ `indexed`): do Template chọn, cần retrieval eval (ADR 010) — xem Q41.4.
- Lưu nội dung để debug (LangSmith, Spec 038).

## 1. Kết quả con cô đọng trong context run cha

`harness/runtime/context_window.py` (`condense_child`, `condense_children`), gọi trong `_base_context` (graphs). Chỉ
đổi **view** của lượt model (`ModelContext.child_results`):

| Phần của `ChildResult` | Context run cha |
| --- | --- |
| `summary`, `citations`, `partial`, `failure`, `human_result` | Giữ nguyên |
| `report` (mới) | Report cuối của con: claim + `claim_type`, `metric_id`, `formula_ref`, giả thuyết, hạn chế. `source_refs` lọc về `citations` (`scoped_report`) |
| Evidence của nguồn con đã cite | Giữ, `excerpt` cắt tối đa `CAI_CONTEXT_CHILD_EVIDENCE_CHARS` (800) ký tự + ghi chú "đã cắt N ký tự; nguyên văn nằm ở run con" |
| Evidence nguồn con không cite (tool, truy xuất `indexed`) | Chỉ còn `source_ref` (`excerpt` = "Nội dung nằm ở run con; cite được bằng source_id") |
| Corpus `full_context` con nạp đầu run | Bỏ; con cite corpus thì giữ một evidence mỗi `source_id`, không trích |
| `metrics_results` | Giữ nguyên (đã gọn: giá trị, đơn vị, công thức, nguồn) |

- **Không đổi gì được lưu**: `assignments.result`, `runs.output`, state của run cha (checkpoint) giữ `ChildResult` đủ
  evidence thô như trước — chỉ thêm field `report` (mặc định None, kết quả cũ đọc được). Spec 040 suy nguồn của con và
  lineage `messages.source_refs` từ `assignments.result`; trao đổi giữa agent cũng đọc từ đó.
- **Kiểm citation không đổi**: `known_source_ids`, luật evidence (`returned_sources`), `platform_final`, kết quả trả
  cha đọc state (evidence thô). Run cha cite nguồn con không cite vẫn hợp lệ như trước (nguồn có thật trong cây); nguồn
  không có trong cây vẫn bị chặn.
- **Kiểm quyền trước lượt model** (`AuthorizedContextModel`) chạy trên view: mọi `source_id` của nhánh con vẫn có trong
  view (dạng `source_ref`) nên vẫn được kiểm `source.read` mỗi lượt; corpus không còn trong view thì không cần kiểm.
  Report của con trước đây không vào context; nay vào nên `source_refs` của report lọc về citation (nguồn có thật) — nếu
  không, nguồn bịa trong report run con sẽ bị kiểm quyền như nguồn thật và đẩy run cha vào chờ quyền.
- **Run cha cần kiểm lại một con số**: dùng file con đã export (có trong sandbox của run cha, Spec 024) hoặc giao việc
  lại với yêu cầu cụ thể. Không thêm tool "đọc evidence của con" vì sẽ đổi giao thức quyết định (Q41.3).
- Instructions của OpenAI port mô tả `child_results` mới (summary, report, citation, evidence cắt ngắn).
- Đúng mẫu ngành: agent con làm việc trong context riêng, chỉ trả kết quả cô đọng cho agent điều phối (Anthropic
  multi-agent research system; Claude Code subagents) — §9.

## 2. Lược kết quả tool cũ đã dùng

`clear_consumed` / `cleared_keys` (`context_window.py`), áp trong `_base_context` cho mọi lượt trừ lượt cuối:

- Áp cho `tool_results` (tool connector, `code_sandbox`, effect tool) và kết quả `retrieve_evidence` (`indexed`) của
  chính run. Không lược: corpus `full_context` (tài liệu nền), `metrics_results` (đã gọn), file đính kèm, kết quả lỗi.
- **Ngưỡng + đợt** (như `clear_tool_uses` của Anthropic: `trigger`, `keep`): ở lượt mà tổng ký tự kết quả còn nguyên
  vượt `CAI_CONTEXT_CLEAR_TRIGGER_CHARS` (40 000), mọi kết quả cũ thành dòng tóm tắt **một lần**, chỉ giữ
  `CAI_CONTEXT_KEEP_TOOL_RESULTS` (3) kết quả gần nhất và kết quả mới từ sau lượt model trước (model chưa xem). Đã lược
  thì giữ lược. Run ngắn/kết quả nhỏ không bị lược.
- Dòng tóm tắt thay `excerpt`, giữ `source_ref` (nên `source_id` vẫn cite được, vẫn kiểm quyền):
  `[Đã lược khỏi context: kết quả <tool> <args rút gọn>, <N> ký tự, của lời gọi ở bước <k>. source_id vẫn cite được; cần
  lại nội dung thì gọi lại tool.]`
- Tất định từ state: tập bị lược tính lại mỗi lượt bằng cách phát lại các lượt từ `result_notes` (key state mới:
  `<field>:<index>` → bước tạo ra, thứ tự, args rút gọn ≤ 160 ký tự, tool) — không lưu thêm nội dung; args đã có trong dòng
  hoạt động (Spec 025). Checkpoint cũ thiếu `result_notes` → kết quả coi như cũ nhất.
- **Lượt cuối không tool (`finalize`, Spec 036)** thấy lại đủ kết quả của run (`restore_own_results`) vì không gọi lại
  tool được.
- Data dictionary của `describe_*` và outline Sheet bị lược như mọi kết quả khi vượt ngưỡng; core không có quy tắc theo
  tên tool (Q41.2).

**Lệch so với brief (có số liệu):** brief đề xuất giữ N kết quả gần nhất ở **mọi** lượt. Đo trên cây thật: lược mỗi lượt
làm phần đầu request đổi ở mỗi lượt (kết quả ở ranh giới bị thay), phần trùng với lượt trước giảm và chi phí theo trọng
số cache **tăng** cho run con (A04: 213k → 234k ký tự-tính-trọng-số). Lược theo ngưỡng giữ prefix lâu hơn; đặt
`CAI_CONTEXT_CLEAR_TRIGGER_CHARS=0` để có đúng hành vi của brief. Tài liệu Anthropic cũng nêu lược kết quả làm mất cache
của prefix nên cần lược đủ nhiều mỗi lần (`clear_at_least`).

## 3. Prefix ổn định cho prompt cache

OpenAI port (`openai_model.py`); không đổi nội dung, quyền hay thẩm quyền của chỉ dẫn:

1. **System instructions chỉ gồm phần ổn định trong run**: instructions agent, role, skill, tool/agent được phép, quy
   tắc chung, khối theo loại context. Phần đổi theo lượt — `Bước hiện tại: <phase>` + chỉ dẫn của phase, khối sandbox
   (danh sách file đổi khi có export mới) — chuyển sang **message `developer` cuối input** (`_step_instructions`), cùng
   thẩm quyền với system instructions, không nằm trong dữ liệu.
2. **Input** = `[user: context JSON (+ ảnh đính kèm), developer: chỉ dẫn của bước]` (trước là chuỗi context, hoặc một
   message user khi có ảnh).
3. **Thứ tự key của context JSON** (`_PAYLOAD_ORDER`): ổn định cho mọi lượt của agent trước (`agent_id`, corpus
   `full_context` ở `knowledge_results`, `tools`, `corpora`, `delegates`, `effects`, `members`, `debate_option`) → ổn
   định trong run (`history`, `objective`, `input_refs`, `attachments`) → lớn dần (`child_results`, `metrics_results`,
   `retrieved_knowledge` — kết quả `retrieve_evidence`, tách khỏi corpus nạp sẵn, `tool_results`) → đổi mỗi lượt
   (`proposal`, `debate`, `feedback`, `run_id`, `phase`, `budget`).

Schema structured output và tool hosted (`code_interpreter`) do provider đặt trước instructions; tool hosted chỉ gắn khi
sandbox có file và mang container id của run, nên lượt đầu có file và lần tạo lại container vẫn mất cache (Q41.6).
Không dùng `prompt_cache_key`: với GPT-5.6 tham số này chỉ để tách sổ cache, không cần cho routing.

## 4. Token cache trong ngân sách

- OpenAI port báo `usage.input_tokens_details.cached_tokens` (`report_usage(cached_input_tokens=…)`); model scripted khai
  `usage.cached_input_tokens`.
- **Token tính ngân sách** = `input − cached + cached × CAI_BUDGET_CACHED_INPUT_WEIGHT + output`
  (`budget.weighted_tokens`). Dùng cho ngân sách run (`model_tokens`, dự báo lượt tới), cây (`TreeLimits.cached_input_weight`,
  SQL `_TREE_USAGE`), dòng ngân sách cho model, `tree_tokens_used` của dòng hoạt động và `usage:report`.
- Mặc định **0,1** = giá đọc cache / giá token vào thường của GPT-5.6 (model trong `configs/models.json`) theo tài liệu
  prompt caching của OpenAI. Trọng số 1 = như Spec 036. Ghi cache (GPT-5.6: 1,25× trên phần được ghi) không tách được
  từ usage hiện đọc nên tính 1× (Q41.1).
- **Migration 0033** (`0033_cached_input_tokens`): `run_usage.cached_input_tokens`, `run_tree_budgets.cached_input_tokens`
  (BIGINT, mặc định 0; dòng cũ = 0, không backfill). `input_tokens` giữ nghĩa cũ (gồm phần cache). Đánh số 0033 vì 0032
  có thể được nhánh sửa finding High của audit dùng; gộp sau 0032 thì đổi `down_revision` thành `"0032"`.
- `usage:report`: cột `tokens` là token tính ngân sách (trần gợi ý cùng đơn vị với env), thêm cột `cache` (tỷ lệ token
  vào đọc từ cache) và dòng giải thích trọng số; JSON thêm `input_tokens`, `cached_input_tokens`, `cache_ratio`,
  `cached_input_weight`.

## 5. Template `green_sm_fleet`

- A02, A03, A04: mã phạm vi đã xác nhận trong objective (khu vực kèm điểm/trạm, mã xe) thì dùng thẳng, không đọc lại
  Sheet danh mục chỉ để tra/kiểm; chỉ đọc khi objective thiếu mã cần dùng hoặc cần trường không có trong objective. Giữ
  quy tắc: phạm vi không có trong danh mục thì không tự thay, không hỏi người dùng, trả về agent giao việc kèm mã hợp lệ.
- Skill `chi-so-ha-tang-sac`, `chi-so-tinh-trang-xe`: danh sách trạm/điểm lấy từ objective, thiếu mới tra Sheet.
  `lap-lich-bao-duong` bước 2: objective ghi mã phạm vi đã xác nhận (A01 đã kiểm danh mục trước khi giao).
- Không có mã cụ thể trong prompt (test Template cấm `V###/D0#/ST0#/X0#/KV0#`). Chỉ cấu hình, không logic.

## 6. Cấu hình (ADR 007, validate lúc worker khởi động)

| Biến | Mặc định | Giới hạn | Ý nghĩa |
| --- | --- | --- | --- |
| `CAI_BUDGET_CACHED_INPUT_WEIGHT` | 0.1 | [0, 1] | Trọng số token vào đọc từ cache trong ngân sách và báo cáo |
| `CAI_CONTEXT_KEEP_TOOL_RESULTS` | 3 | 1..50 | Số kết quả tool gần nhất luôn giữ nguyên |
| `CAI_CONTEXT_CLEAR_TRIGGER_CHARS` | 40000 | 0..1000000 | Ngưỡng ký tự kết quả còn nguyên để lược một đợt (0 = mọi lượt) |
| `CAI_CONTEXT_CHILD_EVIDENCE_CHARS` | 800 | 0..20000 | Trần ký tự trích mỗi nguồn con đã cite (0 = chỉ nguồn) |

Giá trị đọc từ env của worker, **không pin** trong snapshot của run (như phần dự trữ của Spec 036): đổi env khi run đang
chạy thì lượt sau dùng giá trị mới (Q41.5). `usage:report` đọc trọng số hiện hành.

## 7. Tương thích

- Không thêm node graph: `GRAPH_VERSION` giữ 3. Key state mới `result_notes` thiếu thì coi như rỗng; checkpoint đang
  chạy resume được.
- `ChildResult.report` mặc định None: kết quả con ghi trước spec đọc được; giao lại cùng kết quả sau nâng cấp có thể
  khác `report` (`ChildResultConflict`) — chỉ ảnh hưởng run đang dở đúng lúc nâng cấp.
- Graph không truyền `context_policy` (test, cách gọi cũ) giữ context đủ như trước; runner luôn truyền policy từ env.
- AGENTS.md: history của model không đổi; phiếu duyệt/wait/reply giữ nguyên; giao việc vẫn chỉ qua `ChildResult`.

## 8. Kết quả đo (trước / sau)

### 8.1. Cây thật (dựng lại từ checkpoint, cùng dữ liệu, thông số mặc định)

| Agent | Ký tự request trước | Sau | Thay đổi | Mỗi lượt (trước → sau) |
| --- | --- | --- | --- | --- |
| A01 | 649 539 | 294 878 | **−55%** | 61k / 266k / 320k → 61k / 108k / 125k |
| A04 | 942 921 | 925 885 | −2% | lược một đợt ở lượt 12 (69k ký tự kết quả tool) |
| A03 | 488 796 | 488 796 | 0 | dưới ngưỡng |
| A02 | 137 144 | 137 144 | 0 | |
| A02 (giao lại) | 526 381 | 526 381 | 0 | dưới ngưỡng |
| **Cả cây** | **2 744 781** | **2 373 084** | **−14%** | |

Thành phần sau: evidence của con trong context A01 458k → 80k ký tự nguồn (trích + source_ref) + 24k report của con.

Ngân sách tính trọng số (ước lượng): phần đầu request trùng nguyên văn request lượt trước của cùng run (giả định cache
trúng toàn bộ phần đó) là 72% (bố cục cũ) → 78% (bố cục mới). Với trọng số 0,1:

| | Ký tự tính ngân sách | ≈ token (2,15 ký tự/token) |
| --- | --- | --- |
| Spec 036 (token cache tính đủ, bố cục cũ) | 2 744 781 | ~1,28M (đo thật: 1 275 404 token vào) |
| Chỉ trọng số cache (bố cục cũ, không cô đọng) | 963 915 | ~0,45M |
| Spec 041 (trọng số + cô đọng + lược + bố cục mới) | 709 183 | ~0,33M (**−74%**) |

Giới hạn của ước lượng: cache của provider không chắc trúng (tối thiểu 1 024 token, đơn vị 128 token, định tuyến theo
máy, TTL); bố cục cũ thực tế còn mất cache khi khối sandbox trong instructions đổi (dựng lại từ checkpoint không thấy
được) và khi `code_interpreter` bật lần đầu (cả hai bố cục). Số thật: chạy lại với model thật rồi đọc
`npm run usage:report` (cột `cache`).

### 8.2. Đường model scripted (integration `test_green_sm_flow`, PostgreSQL + MCP fleet-db giả lập)

Lượt tổng hợp của A01: `child_results` 10 414 → 6 138 ký tự (−41%), cả request 40 280 → 36 004 ký tự (−11%; con nhỏ vì
corpus Drive chưa nạp trong test). Các lượt của A02/A03 không đổi kích thước (dưới ngưỡng lược). Đây là dữ liệu tổng
hợp, không phải bằng chứng chất lượng trả lời của model thật.

## 9. Chuẩn ngành

| Mẫu | Tham chiếu | Ở cAI |
| --- | --- | --- |
| Sub-agent context riêng, trả kết quả cô đọng | Anthropic, *How we built our multi-agent research system* (https://www.anthropic.com/engineering/multi-agent-research-system); Claude Code subagents (https://docs.claude.com/en/docs/claude-code/sub-agents) | `condense_child`: summary + report + citation + trích ngắn; evidence thô ở run con |
| Lược kết quả tool đã dùng (tool-result clearing), giữ N gần nhất, kích hoạt theo ngưỡng | Anthropic context engineering (https://agentic-ai.readthedocs.io/en/latest/ContextEngineering/anthropic/), *Fighting context rot* (https://inkeep.com/blog/fighting-context-rot), Claude context editing `clear_tool_uses` (`trigger`, `keep`, `clear_at_least`; lược làm mất cache prefix) (https://platform.claude.com/docs/en/build-with-claude/context-editing) | `cleared_keys`: ngưỡng ký tự + giữ 3 + lược theo đợt; dòng tóm tắt giữ `source_id` |
| Prefix ổn định trước, nội dung động sau; token cache giảm giá | OpenAI prompt caching (https://developers.openai.com/api/docs/guides/prompt-caching): cache theo prefix khớp nguyên văn (từ 1 024 token), tool và schema thuộc prefix, đặt chỉ dẫn/tài liệu ổn định đầu và nội dung động cuối; GPT-5.6 đọc cache 0,1×, ghi cache 1,25×; `usage.input_tokens_details.cached_tokens` | Instructions ổn định, chỉ dẫn của bước ở message developer cuối, thứ tự key context; trọng số 0,1 |
| Compaction bằng model | Anthropic context engineering | Không làm (ngoài phạm vi) |

Khác biệt có chủ ý:

- Không có ghi chú/bộ nhớ của agent giữa các lượt: mỗi lượt là một request mới từ state (không có transcript output của
  model), nên kết quả bị lược là mất hẳn khỏi tầm nhìn của model tới khi gọi lại tool. Vì vậy lược theo ngưỡng (không lược
  ở run ngắn) và lượt cuối thấy đủ kết quả.
- Nguồn con không cite vẫn có trong view dưới dạng `source_ref` (không nội dung) để kiểm quyền và lineage giữ nguyên.

## Kiểm chứng

- Unit `tests/unit/test_context_window.py`: view con cô đọng (không evidence thô, nguồn đã cite cắt ngắn, nguồn khác
  chỉ `source_ref`, corpus con bỏ), state giữ evidence thô, citation của run cha vẫn kiểm đúng (nguồn đã cite / không
  cite / không có trong cây); lược kết quả (dòng tóm tắt giữ `source_id`, giữ N gần nhất, ngưỡng + đợt + giữ lược, kết
  quả mới/lỗi không lược, lượt cuối thấy đủ), `result_notes`; thứ tự key context, instructions không đổi khi đổi phase,
  message developer cuối; trọng số token cache (công thức, port OpenAI đọc `cached_tokens`, ngân sách run + cây); env;
  báo cáo usage (`cache`). Cập nhật `test_model_port.py`, `test_run_budgets.py`, `test_code_sandbox.py`,
  `test_file_upload.py` cho bố cục input mới.
- Integration: `test_green_sm_flow.py` (A01 nhận kết quả con cô đọng, mọi nguồn của nhánh con vẫn có, report của con
  tới A01, `assignments.result` giữ evidence thô, câu trả lời vẫn cite đúng nguồn sandbox của con),
  `test_run_budgets_flow.py` (cột `cached_input_tokens`, `tree_tokens_used` và báo cáo theo trọng số),
  `test_unified_graph_flow.py` (corpus của cháu không vào context gốc nhưng còn trong `assignments.result`),
  `test_migrations.py` (0033).
- Model scripted, dữ liệu tổng hợp; số liệu cây thật ở §8.1 là dựng lại từ checkpoint, chưa phải số cache thật.

## Câu hỏi mở

- Q41.1: Trọng số 0,1 theo giá đọc cache của GPT-5.6. Ghi cache tính 1,25× trên phần được ghi nhưng Responses API usage
  đang đọc không tách phần ghi (`cache_write_tokens` có trong tài liệu GPT-5.6 nhưng chưa đọc) — có cần tính phần ghi
  1,25× vào ngân sách không?
- Q41.2: Ngưỡng 40 000 ký tự / giữ 3 chọn từ một cây đo được. Có cần Template đánh dấu tool không bao giờ lược (như
  `exclude_tools` của Anthropic; ví dụ data dictionary của `describe_*`) hoặc chỉ gửi một lần?
- Q41.3: Run cha muốn xem nguyên văn evidence của con: hiện dùng file con đã export trong sandbox hoặc giao việc lại. Có
  cần tool built-in đọc evidence của con (gộp vào spec 043 vì đổi giao thức quyết định)?
- Q41.4: Corpus `full_context` chiếm 38% ký tự request (mỗi agent nạp 2–3 corpus, 32–37k ký tự mỗi lượt; corpus quy
  định chung 25k bind cho mọi agent). Có cache thì rẻ, nhưng vẫn chiếm context. Có xem lại binding corpus theo agent
  trong Template, hoặc chuyển corpus lớn sang `indexed` (cần retrieval eval, ADR 010)?
- Q41.5: Bốn thông số đọc từ env, không pin theo run. Có cần pin (như trần token của org) không?
- Q41.6: `code_interpreter` chỉ gắn khi sandbox có file (tránh lời gọi code giữ chỗ) nên tool trong prefix đổi một lần
  mỗi run, và container id khác nhau giữa các run nên prefix không dùng chung giữa run. Xử lý cùng spec 043?
- Q41.7: Cache breakpoint tường minh của GPT-5.6 (`prompt_cache_options.mode = explicit`) tránh ghi cache phần đuôi đổi
  mỗi lượt, cần đưa instructions vào message developer có breakpoint. Có làm sau khi có số cache thật không?
