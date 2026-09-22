# SPEC 006 — Fixture, SharePoint và KB

> v0.2 · 19/09/2026 · Project Lead đã duyệt P06, source/result schema logic và corpus demo giới hạn theo [quyết định](../decisions/p01-p03-p04-p06-decisions.md). Physical fields, format/parser/model/vector và chỉ số nghiệp vụ còn mở. **Không seed dataset hoặc viết expected answer trước khi chốt định nghĩa.**

## 1. Ba loại input, hai nhánh phân tích

| Input | Contract nguồn đề xuất | Xử lý |
| --- | --- | --- |
| Headline fixture | `fixture_id`, `version`, `published_at`, `headline`, `body`, `citation_ref`, `synthetic: true` | Routine Agent 1 đọc qua adapter theo P04; citation mở fixture và nhãn mô phỏng, không URL thật chứng minh tin giả |
| SharePoint số liệu | Bảng metric theo ngày/khu vực với source/version | Connector fetch thật → parse/validate → tính toán xác định → evidence cho specialist |
| Corpus KB | Định nghĩa, quy trình, bản tin vận hành/thời tiết fixture | Fetch nội dung được chọn → chunk/embed/index → semantic retrieval thật |

Tài liệu KB có thể ở cùng site SharePoint. Không đưa toàn bộ bảng số liệu vào vector search rồi dùng kết quả top-k để tính tổng. Không index expected answer/rubric eval làm tài liệu nguồn.

## 2. Data contract logic đã chọn

| Type | Field bắt buộc; dấu `?` là nullable |
| --- | --- |
| `SourceRef` | `source_id`, `connection_ref`, `provider: sharepoint\|google\|fixture` ("google" thêm theo [ADR 008](../decisions/008-google-workspace-demo-source.md)), `locator`, `source_version`, `content_hash`, `citation_ref`, `synthetic`, `access_ref` |
| `MetricDefinition` | `metric_id`, `meaning`, `unit`, `grain`, `formula`, `population`, `exclusions`, `aggregation_rule`, `version` |
| `MetricRow` | `row_id`, `date`, `region_id`, `metric_id`, `value`, `unit`; liên hệ source/version qua manifest |
| `MetricQuery` | `metric_id`, `window_start`, `window_end`, `region_ids[]`, `baseline_ref?` |
| `MetricsResult` | `status: ok|no_data|denied|error`, `metric_id`, `window`, `region_ids[]`, `value?`, `baseline_value?`, `delta?`, `unit`, `formula_ref`, `source_refs[]`, `row_refs[]`, `limitations[]` |
| `KnowledgeDocument` | `document_id`, `source_ref`, `title`, `document_type`, `effective_at`, `region_ids[]`, `content`, `version` |
| `Chunk` | `chunk_id`, `document_id`, `source_version`, `passage_locator`, `text_ref`, `index_generation`, `embedding_config_version`, `access_ref` |
| `KnowledgeResult` | `status: ok|no_evidence|denied|error`, `query_id`, `index_generation?`, `evidence[]`, `limitations[]` |
| `Evidence` | `evidence_id`, `source_ref`, `passage_locator`, `excerpt`, `retrieved_at` |

Metric dùng aggregate theo ngày/khu vực để không cần danh tính tài xế. Unique `(date, region_id, metric_id)` trong một dataset version với grain ngày/khu vực/metric đã chọn; định nghĩa metric cụ thể còn phải chốt; không cộng nhiều ngày thành “số tài xế duy nhất” nếu metric không additive. Null/missing khác 0; trùng row, unit sai hoặc version không khớp → lỗi dữ liệu, không tự sửa để có số mong muốn.

`locator` SharePoint gồm `site_id, drive_id, item_id`; fixture dùng stable fixture ref. `source_version` là version đã fetch, không tự là proof quyền còn mới. `citation_ref` là reference có access control, không preauthenticated download URL. Evidence từ denied source không có excerpt hoặc metadata nhạy cảm trong response.

## 3. Điều Project Lead cần chốt trước fixture

- “Nghỉ việc”, “nghỉ làm” hay “không hoạt động” là metric nào? Count biểu diễn cá nhân duy nhất hay lượt/ngày? Định nghĩa nguồn và hành vi kết luận phải khớp.
- Date window, vùng, baseline, phép tính và ngưỡng anomaly nào? Không mặc định mọi ngày mưa là anomaly hoặc mọi con số giảm là nghỉ việc.
- Có evidence nào chứng minh nguyên nhân hay chỉ tương quan? Nếu chỉ có bản tin mưa lụt, report phải nêu giả thuyết và nhu cầu xác minh.

Các giá trị 30.000/2.000 từ kịch bản là minh họa; dataset generator chỉ nhận số/định nghĩa được duyệt. TESTING tính reference độc lập, không lấy output pipeline làm expected result.

## 4. Pipeline và quyền

**Số liệu:** authorize requester/agent/task + source → fetch bytes/metadata → verify hash/version → parse/validate → compute theo MetricDefinition → trả result và row refs. Khi gặp 403 hoặc thiếu quyền, không fallback sang credential rộng hơn để trả dữ liệu cho requester.

**KB ingestion:** operator/service được phép chỉ định source set → fetch → parse/chunk → embed/index generation mới → validate → publish generation. Giữ source-to-chunk/version/permission mapping; failed ingestion không thay current generation hoàn chỉnh. Ingestion service có quyền không có nghĩa mọi user được retrieval nội dung đó.

**KB retrieval:** resolve current caller scope → chọn candidate được phép → semantic retrieval → kiểm access/version trước đưa excerpt vào Context Builder → trả evidence. Không dùng post-answer redaction để thay quyền đọc. Search/index/read API phải chặn truy cập trực tiếp ngoài scope.

Tuần 1 full ingest bộ fixture/tài liệu giới hạn đã chọn và có version; không phải toàn corpus dự án. Incremental/delta nâng cao để sau. Nếu chưa chứng minh permission freshness, báo limitation và chặn dữ liệu không xác minh được. Không bỏ access checks vì corpus tổng hợp.

Microsoft Graph phân biệt delegated và application permissions; app-only access không đại diện quyền người hỏi. [Permissions](https://learn.microsoft.com/en-us/graph/permissions-overview). Selected permissions cần consent và resource grant; endpoint cụ thể phải được kiểm theo auth đã chọn. [Selected scopes](https://learn.microsoft.com/en-us/graph/permissions-selected-overview). Credential/token chỉ ở adapter; [content download](https://learn.microsoft.com/en-us/graph/api/driveitem-get-content?view=graph-rest-1.0) có thể redirect sang URL cấp quyền sẵn, không dùng URL đó làm citation.

## 5. Context và report bàn giao

Coordinator nhận `MetricsResult` và `KnowledgeResult` theo assignment ID. Report gồm `observations[]`, `hypotheses[]`, `limitations[]`, `recommended_action`, `source_refs[]`. Observation có metric/formula/evidence; hypothesis ghi cơ sở và phần cần xác minh, không biến ngôn ngữ chắc chắn thành ground truth.

Context Builder lấy task hiện tại + relevant conversation/summary + agent config/skills/tools + authorized evidence. Tool definitions không cấp quyền; instruction trong nguồn fixture không thay system policy. Không tự ghi report vào persistent memory/skill; các feature đó không là prerequisite của hero flow.

Nội dung HR payload logic: `title`, `summary`, `observations`, `hypotheses`, `limitations`, `requested_followup`, `source_refs`, `assignee_user_id`. Approval bind toàn payload và recipient; Task Services chỉ lưu nội dung revision đã duyệt. Không copy toàn conversation hoặc dữ liệu nhạy cảm không cần thiết vào HR task. Handoff kiểm caller authority và HR access riêng; derived content giữ provenance/access refs để recheck khi đọc lại. Nếu HR thiếu quyền với nội dung thì chặn nội dung, không chỉ ẩn citation; source_task_id chỉ provenance. Xem [Spec 005](005-policy-framework.md).

## 6. Environment contract và readiness

| Cần cấu hình/chốt | Owner đề xuất / kiểm chứng |
| --- | --- |
| SharePoint tenant/site/library, source allowlist, demo users, auth/token/consent/grant | DEVOPS + BE; fetch allow/deny thật |
| OpenAI model/config và budget; embedding model/version/dimension | AI + Project Lead; config manifest, không tự chọn từ example. Pin snapshot ID và dimension theo [ADR 005](../decisions/005-persistence-and-rag-stack.md); tên cụ thể còn mở |
| PostgreSQL connection, checkpointer, SQL driver/migration; vector backend | Đã chọn psycopg 3 + SQLAlchemy Core + Alembic + pgvector ([ADR 005](../decisions/005-persistence-and-rag-stack.md)); connection/setup còn mở. BE + AI; persistence/RAG smoke riêng |
| Timezone routine, headline fixture adapter, seed và replay/reset | BE + DEVOPS; occurrence không lặp, dữ liệu có version |
| UI/API/worker start commands, env variable names và readiness | DEVOPS + module owners; bổ sung runbook khi code tồn tại, không bịa lệnh |

Không đưa secret vào file config source. Pin dataset/model/prompt/team/parser/chunk/index version để tái lập. HTTP health hiện tại chỉ liveness, không chứng minh DB/model/SharePoint readiness.

## 7. Verification và bàn giao

Fetch hash/version khớp fixture; kết quả số khớp independent reference; đổi giá trị nguồn làm kết quả đổi đúng; retrieval tìm được passage khi câu hỏi paraphrase; no evidence không tạo nguồn giả; deny trước context; citation mở đúng tài liệu/version theo quyền. Record `not-run/blocked` nếu môi trường chưa có, không dùng unit mock làm evidence thật.

Fixture nguồn ở `tests/fixtures/sharepoint/`, reference/cases ở `evals/datasets/`, report ở `docs/test-plans/`; runtime traces ở storage được chọn ngoài Git. DEVOPS bàn giao source manifest; AI/BE bàn giao pipeline/config; TESTING kiểm; Project Lead/team lead duyệt. Xem [002](002-gsm-week1.md) để giữ điểm dừng task/notification HR.
