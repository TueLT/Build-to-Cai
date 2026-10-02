# SPEC 052 — Export tự mô tả, tái dùng kết quả tool đọc trong một request, kết quả con có tham chiếu file

- Trạng thái: **Implemented — cài đặt theo yêu cầu Project Lead ngày 03/10/2026 (mọi câu hỏi mở đã chốt); chưa đo live
  (LangSmith, kịch bản GSM).**
- Issue/PR: chưa có.
- Owner và nhóm phối hợp: chưa phân công. Phần A thuộc connector mock `fleet-db` (người phụ trách connector / team AI);
  phần B là core platform; phần C thuộc Template `green_sm_fleet`. Việc báo cho team AI và người phụ trách connector do
  Project Lead quyết định và trao đổi.
- Người/ngày phê duyệt: chưa có (mới chốt từng câu hỏi, chưa duyệt toàn bộ thiết kế).
- Quyết định nền: [Spec 024](024-agent-code-sandbox.md) (sandbox, `result: file`), [Spec 028](028-fleet-mock-db-connector-and-sandbox-template.md)/[Spec 035](035-fleet-db-generator-v3.md)
  (`fleet-db`, đồng hồ mô phỏng), [Spec 012](012-mcp-m1.md) §4 (gate `tool.execute`), [Spec 039](039-tool-catalog-agent-scopes.md)
  (phạm vi tài nguyên), [Spec 041](041-context-efficiency.md) (report của con), [Spec 050](050-source-handles.md) (handle
  nguồn), [review 02/10](../reviews/agent-answer-quality-2026-10-02.md) Q-01, Q-03, Q-04.

## Hiện trạng

Đo ngày 02/10/2026 trên trace LangSmith (review 02/10):

- **Q-01 — gán nhầm mốc (3/3 lần).** A02 export `vehicle_status_asof` hai lần (`time_to` 28/09 và 29/09), dữ liệu đúng,
  nhưng gán 100 xe sẵn sàng cho 28/09 và 116 cho 29/09. A01 tin con và bác bỏ tiền đề **đúng** của quản lý (câu mở màn
  demo). Nguyên nhân: model ghép file theo thứ tự `glob`; tên file và nội dung CSV không mang mốc.
- **Làm lại.** A01 giao A02 "kiểm lại", A02 lặp toàn bộ describe/export: ~258k token vào ≈ 13% của 1,91M token S1. Mỗi run
  con gọi describe 4–5 lần (`{}` + từng view, ~4,7k ký tự/view, song song trong một lượt — **không** trùng trong một run),
  và lặp lại mỗi lần bị giao lại; ở S1 A02 bị giao 4 lần.
- **Q-03.** Trần `CAI_SANDBOX_MAX_FILES_PER_RUN=20` của cả cây run chặn phân tích (S1: A03 `not_allowed` 3 lần; S11: không có
  khuyến nghị). Export lại dữ liệu giống hệt vẫn tốn một chỗ.

Code hiện tại:

| Điểm | Vị trí | Hành vi |
| --- | --- | --- |
| Tên file | `backend/persistence/sandbox.py:137-139`, `:154` | **Platform** đặt tên: `tool_id` đổi `_`→`-` + 8 ký tự cuối của `file_id` **ngẫu nhiên** (`rf_<uuid4>`) + đuôi → `export-tinh-trang-xe-e534c938.csv`. Connector không chọn được tên |
| Trần file | `backend/harness/runtime/sandbox/config.py:21,31`; `backend/persistence/sandbox.py:87,128-135` | Mặc định 20, trần 100; đếm mọi file của cây run trừ file đính kèm, khóa dòng run gốc khi đếm |
| Metadata export | `tools/mcp_fleet_db/server.py:743-749` (`export_as_of`), `:691-696` (`export`) | `as_of`, `time_filter`, `sim_now`, `clock_mode`, `data_as_of`, `rows`, `dataset.digest` chỉ nằm trong `structuredContent`; CSV chỉ có cột của view nguồn (`_stream_csv`, `:609-640`) |
| Metadata tới model | `backend/integrations/mcp_gateway.py:440-472`, `:502-509` | `structuredContent` ≤ `FILE_META_MAX_CHARS` (2000) vào `excerpt` của evidence dưới khóa `meta`; **không** lưu vào `run_files`, không vào sandbox |
| Danh sách file trong prompt | `backend/harness/runtime/native_protocol.py:978-984` (và `openai_model.py:757-763`) | Mỗi file: tên, `file_id`, mime, số dòng, cột — không có tool/args/mốc; gợi ý tìm file bằng `glob('/mnt/data/*<tên>')` |
| Kết quả tool | `backend/harness/runtime/types.py:20-32` (`SourceRef`), `:90-95` (`Evidence`), `:110-124` (`ToolCallResult`) | Mỗi lần gọi một `call_id` mới (`mcp_gateway.py:328`), `source_id = mcp:<tool_id>:<call_id>`; audit có `args_digest` (`:333`) nhưng không có tra cứu theo args |
| Kết quả con | `types.py:849-876` (`ChildResult`) | `summary`, `report`, `citations`, `tool_results` (stub); không có danh sách file kèm tham số |
| Khai chỉ đọc | `tools/mcp_fleet_db/server.py:88` | `READ_ONLY`: `readOnlyHint=true`, `idempotentHint=true`; pin trong `ToolManifest.annotations` (`backend/template/model.py:325`), "chỉ ghi nhận, không cấp quyền" (`:314`) |
| Skill | `templates/green_sm_fleet/skills/chi-so-tinh-trang-xe.md:44-49` (cùng mẫu ở `chi-so-ha-tang-sac.md:33-37`, `chi-so-nhu-cau.md:31-35`) | `f(name)` lấy `glob(...)[0]`; báo cáo đòi nêu mốc nhưng code mẫu không kiểm mốc của từng file |

A01 đã được dặn kiểm lại số trên file con đã export (`agents/gsm-quan-ly-doi-xe.yaml:40`), và sandbox của A01 thấy file của
con đã xong (`_VISIBLE_RUNS`, `persistence/sandbox.py:52-63`); nhưng không phân biệt được file nào là mốc nào nên giao lại.

## Đề xuất

### A. Connector `fleet-db` (mock, `tools/mcp_fleet_db/`; không phải core)

1. **Cột mốc trong CSV** (Project Lead chốt 03/10/2026). View tại mốc (`vehicle_status_asof`): thêm cột `as_of` (ISO giờ VN,
   giá trị đã áp sau khi kẹp theo `sim_now`) ở mọi dòng. View có khung thời gian: thêm cột `time_from`, `time_to` đã áp.
   View tĩnh: không thêm. Connector **không** gợi ý tên file (tên do platform đặt, B1).
2. **Khai phiên bản dữ liệu.** Kết quả describe và export khai `data_version` trong `_meta` của kết quả MCP (tên khóa chốt
   khi cài đặt) **chỉ khi** connector bảo đảm cùng args + cùng phiên bản → cùng kết quả. fleet-db: đồng hồ frozen khai
   `sim_now` + `dataset.digest`; accelerated/real không khai (dữ liệu "đến" giữa hai lời gọi) → không tái dùng. Describe
   ổn định: cùng `(view, sim_now, dataset.digest)` → cùng nội dung, thứ tự khóa/cột cố định.

### B. Platform (core, chung cho mọi connector — không biết ngữ nghĩa GSM)

1. **Metadata đi theo file** (Project Lead chốt 03/10/2026: platform giữ phần này). Khi kết quả `result: file` thành file của
   run, platform lưu cùng dòng `run_files`: `tool_id`, args đã chuẩn hóa, `meta` (= `structuredContent` đã cắt theo
   `FILE_META_MAX_CHARS`). Rồi:
   - Danh sách file trong prompt (`native_protocol.py:978-984`, `openai_model.py:757-763`) thêm lời gọi đã sinh ra file,
     ví dụ `export_tinh_trang_xe(view=vehicle_status_asof, time_to=2026-09-29 06:00)`, và `meta` rút gọn. Args là dữ liệu
     platform luôn có, nên sửa được Q-01 với mọi connector.
   - Trong sandbox có `<tên>.meta.json` (tool, args, `meta`, `source_id`) để code đọc được mốc.
   - Tên file vẫn do platform đặt; đề xuất đổi hậu tố ngẫu nhiên thành digest ngắn của args + nội dung (cùng lời gọi, cùng
     dữ liệu → cùng tên; khác dữ liệu → khác tên). Mốc nằm ở danh sách file, cột `as_of` và `.meta.json`, không ở tên.
2. **Tái dùng kết quả tool đọc trong một request (memo).**
   - **Phạm vi (giả định làm việc, câu hỏi mở 1):** một cây run (`root_run_id`) của một org; không qua request khác, org khác.
   - **Khóa:** `(org_id, root_run_id, tool_id, digest manifest/inputSchema đã pin, server origin, digest args chuẩn hóa,
     phạm vi tài nguyên hiệu lực (Spec 039), subject_id nếu binding account: user, data_version connector khai)`.
   - **Hạn dùng** (Project Lead chốt 03/10/2026): chỉ theo `data_version` connector khai (A2). Connector không khai → không
     tái dùng (mặc định an toàn). Không có TTL cố định.
   - **Công tắc** (Project Lead chốt 03/10/2026): bật theo **từng tool** trong mục danh mục connector của deployment
     (`CAI_MCP_DIRECTORY_FILE`); Template không có trường bật/tắt. Ngoài công tắc vẫn cần: binding tier R/RX, manifest đã
     pin khai `readOnlyHint: true` và `idempotentHint: true` (annotation do server tự khai, MCP coi là không tin cậy nên
     không đủ một mình), kết quả gốc `status=ok`, không `truncated`. Thiếu điều kiện nào → gọi thật như nay.
   - **Thứ tự trong gate (`mcp_gateway._invoke`):** bước 1 (binding + args), 2 (quyền requester ∩ agent ∩ task, `source.read`),
     2b (phạm vi) chạy **trước** khi tra memo; chỉ bỏ bước gọi server. Agent không đủ quyền nhận `denied` như hiện tại,
     không bao giờ nhận kết quả memo. Delegation không mở rộng quyền.
   - **Kết quả trả lại:** cùng `source_id`/`citation_ref`/`content_hash` của lần gọi gốc; kiểm citation của run cha
     (`checks.py:70`, `graphs.py:724`) coi nguồn tái dùng là nguồn của cây con dùng nó. Với `result: file`: cùng nội dung
     và cùng tên, thêm một dòng `run_files` trỏ tới file gốc cho run mới thấy (kể cả run con anh em).
   - **Trần file** (Project Lead chốt 03/10/2026): dòng file tái dùng và `.meta.json` **không** tính vào
     `CAI_SANDBOX_MAX_FILES_PER_RUN`; trần giữ 20, xem lại sau khi đo lại.
   - **Audit/tracing:** vẫn ghi một dòng `tool_call` (kết quả `ok_reused`, kèm `call_id` gốc); span LangSmith đánh dấu
     tái dùng. Không thêm kho trace cục bộ.
   - **Lưu trữ:** PostgreSQL (run con chạy ở worker khác), cần migration mới; dọn cùng vòng đời cây run. Hai lời gọi song
     song cùng khóa có thể cùng gọi server (không single-flight ở bản đầu).
   - **Giới hạn đã biết:** describe tái dùng vẫn vào context của run con mới (run mới không có context cũ), nên memo
     chủ yếu tiết kiệm lời gọi server, độ trễ và chỗ file; phần lớn token của ~258k "kiểm lại" chỉ giảm khi A01 không giao
     lại (B3 + C). Đổi đồng hồ thủ công giữa request (frozen → mốc khác) có thể để lại memo theo `data_version` cũ — câu
     hỏi mở 2.
3. **Kết quả con: report cô đọng + tham chiếu artifact** (Project Lead chốt 03/10/2026, theo khuyến nghị của Anthropic).
   - `ChildResult` thêm `artifacts`, platform dựng từ `run_files` của cây con (không do model viết): `file_id`, tên,
     `tool_id`, args, `meta` rút gọn (khóa mốc/khung, `rows`, `truncated`), số dòng, `source_id`; không hash 64 hex.
   - Trong view của run cha, `artifacts` **thay** stub của các `tool_results` con không cite. Kết quả tool đã cite giữ
     evidence như Spec 041; output thô/không cite ở lại run con (state). Nguồn không cite đi dưới dạng danh sách handle
     theo Spec 050.
   - Report của con: thêm vào luật chung của platform (phần chỉ dẫn cho agent nhận việc trong `native_protocol.py`) một
     hướng dẫn **mềm**: report cô đọng, thường khoảng 1.000–2.000 token. **Không** cắt cứng; trần output/ngân sách hiện có
     (Spec 036) giữ nguyên.
   - A01 dùng `artifacts` để kiểm trên file trong sandbox của mình.

### C. Template `green_sm_fleet`

1. Skill `chi-so-tinh-trang-xe` và hai skill cùng mẫu: chọn file theo args trong danh sách file / `.meta.json` / cột `as_of`,
   không theo thứ tự `glob`; in `as_of` (hoặc khung) của từng file và `assert` khớp mốc được giao trước khi tính.
2. A01: nghi số của con thì kiểm trên artifact (file + args + mốc) trong sandbox; chỉ giao lại khi thiếu artifact hoặc
   artifact không đủ, và nói rõ thiếu gì.

## Chuẩn ngành (đã tra cứu)

- Anthropic, "Writing effective tools for agents" (11/09/2025): trả định danh có nghĩa bằng ngôn ngữ tự nhiên thay cho id khó
  hiểu, lỗi chỉ được cách sửa; agent dựa vào tín hiệu như tên file, timestamp
  ([link](https://www.anthropic.com/engineering/writing-tools-for-agents)).
- Anthropic, "Effective context engineering for AI agents" (29/09/2025): metadata (quy ước đặt tên, timestamp) là tín hiệu
  cho agent; subagent trả bản tóm tắt cô đọng, thường 1.000–2.000 token, phần khám phá chi tiết ở lại subagent
  ([link](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)).
- Anthropic, multi-agent research system (13/06/2025): subagent "store their work in external systems, then pass lightweight
  references back to the coordinator" ([link](https://www.anthropic.com/engineering/multi-agent-research-system)).
- Memo trong durable execution: Inngest `step.run()` ghi nhớ kết quả; Temporal không chạy lại activity khi replay
  ([link](https://temporal.io/blog/announcing-openai-agents-sdk-integration)); LangGraph `CachePolicy(key_func, ttl)` ghi nhớ
  kết quả node ([link](https://docs.langchain.com/oss/python/langgraph/fault-tolerance)).
- MCP spec (2025-06-18), tools: annotation là gợi ý, client phải coi là không tin cậy trừ server tin cậy
  ([link](https://modelcontextprotocol.io/specification/2025-06-18/server/tools)).

## Ngoài phạm vi

- Đổi trần `CAI_SANDBOX_MAX_FILES_PER_RUN` hay cách đếm theo agent/bước (Project Lead chốt 03/10/2026: giữ 20, xem lại sau
  khi đo lại).
- Tên file do connector gợi ý (Project Lead chốt 03/10/2026: không làm).
- TTL cố định cho memo; Template bật/tắt tái dùng.
- Cắt cứng report của con.
- Retry/điều phối TPM (Q-02); corpus `full_context`, thứ tự `STABLE_KEYS` (Q-04); handle nguồn (Spec 050).
- Tool KPI cho A01 để tự kiểm tiền đề (Q-12); tái dùng bằng chứng giữa các request (Q-09).
- Tái dùng tool ghi (W/X), `code_sandbox`, `retrieve_evidence`.
- Thêm logic GSM vào core; mọi xử lý mốc/khung trong core chỉ dựa trên args và `meta` chung.

## Acceptance criteria

1. Hai export `vehicle_status_asof` cùng request, `time_to` 28/09 06:00 và 29/09 06:00: hai file tên khác nhau; danh sách
   file trong prompt hiện args (`time_to`) của từng file; CSV có cột `as_of` đúng mốc ở mọi dòng; `.meta.json` của từng
   file có tool, args, `meta.as_of`.
2. Đồng hồ frozen, tool bật tái dùng trong danh mục: export thứ hai giống hệt (cùng tool, args, phạm vi, `data_version`)
   trong cùng request, kể cả từ run con được giao lại: không có lời gọi tới MCP server (log/đếm của server fixture), cùng
   nội dung và tên file, cùng `source_id`.
3. Khác bất kỳ phần nào của khóa (args, phạm vi Spec 039, subject, `data_version`): gọi server thật.
4. Memo không qua request khác (root khác) và không qua org khác: cùng args vẫn gọi server.
5. Agent không có quyền (thiếu `agent.execute`, `source.read`, tool không bind, phạm vi rỗng) nhận `denied`/lỗi như hiện
   tại dù memo có sẵn kết quả; audit ghi `deny`.
6. Không tái dùng khi: connector không khai `data_version` (fleet-db ở đồng hồ accelerated/real), tool không bật trong mục
   danh mục, annotation thiếu `readOnlyHint`/`idempotentHint`, kết quả gốc lỗi hoặc `truncated`. Template không có trường
   bật tái dùng (validate Template từ chối khóa lạ).
7. Dòng file tái dùng và `.meta.json` không tăng số file đếm vào trần; trần mặc định vẫn 20.
8. Mỗi lần tái dùng có một dòng audit `tool_call` kết quả `ok_reused` trỏ `call_id` gốc.
9. View `child_results` của run cha: có `artifacts` đủ file con đã export (tool, args, mốc, số dòng, `source_id`); không còn
   stub `tool_results` không cite; kết quả đã cite vẫn có evidence; state của run con vẫn giữ output thô. A01 cite được
   `source_id` trong `artifacts`.
10. Chỉ dẫn cho agent nhận việc có hướng dẫn report cô đọng (~1.000–2.000 token); report dài hơn không bị cắt.
11. Chạy lại S1 (model thật, đồng hồ frozen 29/09 06:10): không đảo nhãn ngày ở lượt đầu, A01 không giao A02 "kiểm lại".

## Verification

Tất cả **dự kiến, chưa chạy**.

| Test | Nội dung |
| --- | --- |
| `backend/tests/unit/test_fleet_db_server.py` (mở rộng) | cột `as_of`/khung sinh đúng từ args; `data_version` chỉ khai ở đồng hồ frozen (phần không cần DB) |
| `backend/tests/integration/test_fleet_db.py` (mở rộng `test_state_as_of_uses_full_history_and_matches_kpi_snapshot`) | hai mốc → cột `as_of` đúng, khớp `kpi_snapshot` |
| `backend/tests/unit/test_code_sandbox.py` (mở rộng `test_result_file_*`) | `meta` + args lưu cùng file, danh sách file có args, `.meta.json`, tên theo digest, không tính trần |
| `backend/tests/integration/test_mcp_tool_flow.py` (mở rộng) | memo hit/miss theo khóa, không khai `data_version` → không tái dùng, công tắc theo tool, không qua request/org, agent bị từ chối không nhận memo, audit `ok_reused` |
| `backend/tests/unit/test_connector_directory.py` (mở rộng) | trường bật tái dùng theo tool của mục danh mục; Template không khai được |
| `backend/tests/integration/test_code_sandbox_flow.py` (mở rộng) | file tái dùng thấy được ở run con anh em, không tăng số file đếm trần |
| Test mới cho `ChildResult.artifacts` và view `child_results` (vị trí chốt khi cài đặt) | artifact do platform dựng; stub không cite bị thay; evidence đã cite giữ nguyên |

Lệnh: `npm run test:api`; `npm run test:db` (cần `npm run db:up`, `npm run db:migrate`). AC 11 là smoke model thật, ghi
trace LangSmith làm bằng chứng; test scripted không thay được AC 11.

## Câu hỏi mở

Không còn. Project Lead chốt 03/10/2026: đổi đồng hồ frozen giữa request được chấp nhận — memo theo `data_version` cũ tới hết
request (chỉ xảy ra khi demo/kiểm thử), connector không cần báo phiên bản hiện hành.

## Kết quả review

Chưa review. Project Lead chốt 03/10/2026 các câu hỏi về hạn dùng, chủ sở hữu metadata/tên file, công tắc, trần file và dạng
kết quả con, và phạm vi memo là một request (không tái dùng giữa các request của hội thoại: lợi ích đo được
đều nằm trong một request; tái dùng qua hội thoại thêm rủi ro dữ liệu cũ và kiểm quyền mà không có lợi đo được).
