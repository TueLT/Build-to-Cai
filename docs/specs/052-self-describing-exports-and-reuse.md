# SPEC 052 — Export tự mô tả, tái dùng kết quả tool đọc trong một request, kết quả con có tham chiếu file

- Trạng thái: **Draft — Project Lead đồng ý hướng ngày 02/10/2026, chưa duyệt thiết kế, chưa cài đặt.**
- Issue/PR: chưa có.
- Owner và nhóm phối hợp: chưa phân công. Phần A thuộc connector mock `fleet-db` (người phụ trách connector / team AI);
  phần B là core platform; phần C thuộc Template `green_sm_fleet`. Việc báo cho team AI và người phụ trách connector do
  Project Lead quyết định và trao đổi.
- Người/ngày phê duyệt: chưa có.
- Quyết định nền: [Spec 024](024-agent-code-sandbox.md) (sandbox, `result: file`), [Spec 028](028-fleet-mock-db-connector-and-sandbox-template.md)/[Spec 035](035-fleet-db-generator-v3.md)
  (`fleet-db`, đồng hồ mô phỏng), [Spec 012](012-mcp-m1.md) §4 (gate `tool.execute`), [Spec 039](039-tool-catalog-agent-scopes.md)
  (phạm vi tài nguyên), [Spec 041](041-context-efficiency.md) (report của con), [review 02/10](../reviews/agent-answer-quality-2026-10-02.md)
  Q-01, Q-03, Q-04.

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

1. **Cột mốc trong CSV.** View tại mốc (`vehicle_status_asof`): thêm cột `as_of` (ISO giờ VN, giá trị đã áp sau khi kẹp
   theo `sim_now`) ở mọi dòng. View có khung thời gian: thêm `time_from`, `time_to` đã áp. View tĩnh: không thêm.
2. **Tên file gợi ý.** Kết quả export khai tên gợi ý gồm view + mốc/khung, ví dụ
   `vehicle_status_asof-asof-20260929T0600-<ngắn>.csv`, `vehicle_status_log-20260928T0000-20260929T0600-<ngắn>.csv`
   (`<ngắn>` = vài ký tự digest của args). Cách khai theo B1 (khóa trong `structuredContent` hoặc content `resource_link`
   có `name` theo MCP) — chốt cùng B1.
3. **Manifest kèm (tùy chọn).** Nếu B1 không làm phía platform: server trả thêm JSON nhỏ (view, args đã áp, `as_of`/khung,
   `sim_now`, `rows`, `truncated`) để platform lưu cạnh file.
4. **Describe ổn định.** Cùng `(view, sim_now, dataset.digest)` → cùng nội dung (thứ tự khóa/cột cố định), và khai trong
   kết quả phiên bản dữ liệu (`sim_now` + `dataset.digest`) + thời hạn hợp lệ theo chế độ đồng hồ (frozen: không đổi trong
   request; accelerated/real: tới nhịp dữ liệu kế tiếp) để B2 dùng làm khóa.

### B. Platform (core, chung cho mọi connector — không biết ngữ nghĩa GSM)

1. **Metadata đi theo file.** Khi kết quả `result: file` thành file của run, platform lưu cùng dòng `run_files`: `tool_id`,
   args đã chuẩn hóa, `meta` (= `structuredContent` đã cắt theo `FILE_META_MAX_CHARS`). Rồi:
   - Danh sách file trong prompt (`native_protocol.py:978-984`) thêm lời gọi đã sinh ra file, ví dụ
     `export_tinh_trang_xe(view=vehicle_status_asof, time_to=2026-09-29 06:00)`. Chỉ dùng args — dữ liệu platform đã có —
     nên sửa được Q-01 kể cả khi connector không đổi.
   - Tên file: nhận tên gợi ý của connector (A2) nếu có, làm sạch như `_safe_name`/`_ascii_name`, giới hạn độ dài, luôn nối
     hậu tố duy nhất; không có gợi ý thì hậu tố là digest ngắn của args thay cho phần ngẫu nhiên của `file_id`.
   - Trong sandbox có `<tên>.meta.json` (tool, args, `meta`, `source_id`) để code đọc được mốc. Không tính vào trần file.
   Lý do làm ở platform: mọi connector `result: file` đều gặp cùng vấn đề, và args là thứ duy nhất platform chắc chắn có;
   phương án chỉ làm ở connector (A1–A3) để ngỏ ở câu hỏi mở 3.
2. **Tái dùng kết quả tool đọc trong một request (memo).**
   - **Phạm vi:** một cây run (`root_run_id`) của một org; không qua request khác, org khác.
   - **Khóa:** `(org_id, root_run_id, tool_id, digest manifest/inputSchema đã pin, server origin, digest args chuẩn hóa,
     phạm vi tài nguyên hiệu lực (Spec 039), subject_id nếu binding account: user, phiên bản dữ liệu connector khai)`.
   - **Điều kiện:** binding tier R/RX; manifest đã pin khai `readOnlyHint: true` **và** `idempotentHint: true`; mục danh mục
     connector của deployment bật tái dùng (annotation do server tự khai, MCP coi là không tin cậy nên không đủ một mình);
     kết quả gốc `status=ok`, không `truncated`, còn trong thời hạn connector khai. Thiếu điều kiện nào → gọi thật như nay.
   - **Thứ tự trong gate (`mcp_gateway._invoke`):** bước 1 (binding + args), 2 (quyền requester ∩ agent ∩ task, `source.read`),
     2b (phạm vi) chạy **trước** khi tra memo; chỉ bỏ bước gọi server. Agent không đủ quyền nhận `denied` như hiện tại,
     không bao giờ nhận kết quả memo. Delegation không mở rộng quyền.
   - **Kết quả trả lại:** cùng `source_id`/`citation_ref`/`content_hash` của lần gọi gốc; kiểm citation của run cha
     (`checks.py:70`, `graphs.py:724`) coi nguồn tái dùng là nguồn của cây con dùng nó. Với `result: file`: cùng nội dung
     và cùng tên, thêm một dòng `run_files` trỏ tới file gốc cho run mới thấy (kể cả run con anh em), **không** tính vào
     trần file.
   - **Audit/tracing:** vẫn ghi một dòng `tool_call` (kết quả `ok_reused`, kèm `call_id` gốc); span LangSmith đánh dấu
     tái dùng. Không thêm kho trace cục bộ.
   - **Lưu trữ:** PostgreSQL (run con chạy ở worker khác), cần migration mới; dọn cùng vòng đời cây run. Hai lời gọi song
     song cùng khóa có thể cùng gọi server (không single-flight ở bản đầu).
   - **Giới hạn đã biết:** describe tái dùng vẫn vào context của run con mới (run mới không có context cũ), nên memo
     chủ yếu tiết kiệm lời gọi server, độ trễ và chỗ file; phần lớn token của ~258k "kiểm lại" chỉ giảm khi A01 không giao
     lại (B3 + C).
3. **Kết quả con có danh sách artifact.** `ChildResult` thêm `artifacts`: platform dựng từ `run_files` của cây con (không do
   model viết): `file_id`, tên, `tool_id`, args, `meta` rút gọn (giữ khóa mốc/khung, `rows`, `truncated`), số dòng,
   `source_id`. Gọn (không hash 64 hex) để không làm nặng `child_results` (Q-04). A01 dùng danh sách này để kiểm trên file
   trong sandbox của mình.

### C. Template `green_sm_fleet`

1. Skill `chi-so-tinh-trang-xe` và hai skill cùng mẫu: chọn file theo tên/args/cột `as_of`, không theo thứ tự `glob`; in
   `as_of` (hoặc khung) của từng file và `assert` khớp mốc được giao trước khi tính.
2. A01: nghi số của con thì kiểm trên artifact (file + args + mốc) trong sandbox; chỉ giao lại khi thiếu artifact hoặc
   artifact không đủ, và nói rõ thiếu gì.

## Chuẩn ngành (đã tra cứu)

- Anthropic, "Writing effective tools for agents" (11/09/2025): trả định danh có nghĩa bằng ngôn ngữ tự nhiên thay cho id khó
  hiểu, lỗi chỉ được cách sửa; agent dựa vào tín hiệu như tên file, timestamp
  ([link](https://www.anthropic.com/engineering/writing-tools-for-agents)).
- Anthropic, "Effective context engineering for AI agents" (29/09/2025): metadata (quy ước đặt tên, timestamp) là tín hiệu
  cho agent; subagent trả kết quả cô đọng
  ([link](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)).
- Anthropic, multi-agent research system (13/06/2025): subagent lưu output ra hệ thống ngoài và chuyển tham chiếu nhẹ cho
  coordinator ([link](https://www.anthropic.com/engineering/multi-agent-research-system)).
- Memo trong durable execution: Inngest `step.run()` ghi nhớ kết quả; Temporal không chạy lại activity khi replay
  ([link](https://temporal.io/blog/announcing-openai-agents-sdk-integration)); LangGraph `CachePolicy(key_func, ttl)` ghi nhớ
  kết quả node ([link](https://docs.langchain.com/oss/python/langgraph/fault-tolerance)).
- MCP spec (2025-06-18), tools: annotation là gợi ý, client phải coi là không tin cậy trừ server tin cậy; có content
  `resource_link` mang `name` ([link](https://modelcontextprotocol.io/specification/2025-06-18/server/tools)).

## Ngoài phạm vi

- Đổi giá trị trần `CAI_SANDBOX_MAX_FILES_PER_RUN` hay cách đếm theo agent/bước (Q-03 phần còn lại).
- Retry/điều phối TPM (Q-02); metadata nguồn gọn, corpus `full_context`, thứ tự `STABLE_KEYS` (Q-04 A–C).
- Tool KPI cho A01 để tự kiểm tiền đề (Q-12); tái dùng bằng chứng giữa các request (Q-09).
- Tái dùng tool ghi (W/X), `code_sandbox`, `retrieve_evidence`.
- Thêm logic GSM vào core; mọi xử lý mốc/khung trong core chỉ dựa trên args và `meta` chung.

## Acceptance criteria

1. Hai export `vehicle_status_asof` cùng request, `time_to` 28/09 06:00 và 29/09 06:00: hai file có tên khác nhau chứa mốc
   tương ứng, CSV có cột `as_of` đúng mốc ở mọi dòng; danh sách file trong prompt hiện args của từng file.
2. Export thứ hai giống hệt (cùng tool, args, phạm vi, phiên bản dữ liệu) trong cùng request, kể cả từ run con được giao
   lại: không có lời gọi tới MCP server (log/đếm của server fixture), cùng nội dung và tên file, cùng `source_id`, số file
   đếm vào trần không tăng.
3. Khác bất kỳ phần nào của khóa (args, phạm vi Spec 039, subject, phiên bản dữ liệu/hết hạn): gọi server thật.
4. Memo không qua request khác (root khác) và không qua org khác: cùng args vẫn gọi server.
5. Agent không có quyền (thiếu `agent.execute`, `source.read`, tool không bind, phạm vi rỗng) nhận `denied`/lỗi như hiện
   tại dù memo có sẵn kết quả; audit ghi `deny`.
6. Tool thiếu `readOnlyHint`/`idempotentHint`, mục danh mục không bật tái dùng, kết quả gốc lỗi hoặc `truncated`: không tái
   dùng.
7. Mỗi lần tái dùng có một dòng audit `tool_call` kết quả `ok_reused` trỏ `call_id` gốc.
8. `ChildResult.artifacts` có đủ file con đã export với tool, args, mốc, số dòng; A01 cite được `source_id` trong đó.
9. Chạy lại S1 (model thật, đồng hồ frozen 29/09 06:10): không đảo nhãn ngày ở cả lượt đầu, A01 không giao A02 "kiểm lại".

## Verification

Tất cả **dự kiến, chưa chạy**.

| Test | Nội dung |
| --- | --- |
| `backend/tests/unit/test_fleet_db_server.py` (mở rộng) | tên gợi ý và cột `as_of`/khung được sinh đúng từ args (phần không cần DB) |
| `backend/tests/integration/test_fleet_db.py` (mở rộng `test_state_as_of_uses_full_history_and_matches_kpi_snapshot`) | hai mốc → cột `as_of` đúng, khớp `kpi_snapshot` |
| `backend/tests/unit/test_code_sandbox.py` (mở rộng `test_result_file_*`) | tên file theo gợi ý/digest args, `meta` lưu cùng file, danh sách file có args, `.meta.json` không tính trần |
| `backend/tests/integration/test_mcp_tool_flow.py` (mở rộng) | memo hit/miss theo khóa, không qua request/org, agent bị từ chối không nhận memo, audit `ok_reused` |
| `backend/tests/integration/test_code_sandbox_flow.py` (mở rộng) | file tái dùng thấy được ở run con anh em, không tăng số file đếm trần |
| Test mới cho `ChildResult.artifacts` (vị trí chốt khi cài đặt) | artifact do platform dựng, đủ trường, gọn |

Lệnh: `npm run test:api`; `npm run test:db` (cần `npm run db:up`, `npm run db:migrate`). AC 9 là smoke model thật, ghi trace
LangSmith làm bằng chứng; test scripted không thay được AC 9.

## Câu hỏi mở

1. **Phạm vi memo:** một request (cây run gốc) như đề xuất, hay cả hội thoại (S10 hỏi tiếp sẽ tái dùng được, nhưng chạm Q-09
   và rủi ro dữ liệu cũ)?
2. **Hạn dùng:** theo phiên bản dữ liệu connector khai (A4), TTL cố định trong danh mục connector, hay cả hai? Connector
   không khai gì thì không tái dùng hay dùng TTL mặc định?
3. **Manifest/tên file:** platform lo (B1, chung mọi connector) hay để connector tự lo (A2–A3, chỉ fleet-db được lợi)?
   Nếu platform nhận tên gợi ý, khai qua khóa trong `structuredContent` hay content `resource_link`?
4. **Bật tái dùng ở đâu:** chỉ mục danh mục connector (deployment), hay Template cũng được bật/tắt theo tool?
5. **Q-03:** file tái dùng và `.meta.json` không tính trần như đề xuất — có cần thêm trần riêng cho dòng alias, và đổi trần
   20 có làm cùng đợt không?
6. **Artifact và `tool_results` của con:** `artifacts` thay phần stub `tool_results` trong `child_results` (giảm token, Q-04)
   hay chỉ thêm vào?

## Kết quả review

Chưa review.
