# TODO — Các proposal cần chốt

> Cập nhật 18/09/2026 · Project Lead và team leads review · ưu tiên hero flow GSM tuần 1, deadline 22/09/2026.

Đây là checklist quyết định, không phải danh sách feature đã được phép code. P01–P06 và các mục bên dưới **chưa được duyệt**; merge tài liệu không thay approval. Khi chốt, ghi lựa chọn cuối cùng, người duyệt và ngày tại mục tương ứng, đồng thời cập nhật spec liên quan. Nếu chỉ duyệt một phần, giữ các mục còn lại chưa đánh dấu.

Nguồn chi tiết: [spec index](docs/specs/README.md), [scope toàn platform](docs/scope.md), [roadmap](roadmap.md). Checklist này tổng hợp các proposal kỹ thuật vừa thảo luận cho tuần 1; không thay danh mục scope/câu hỏi mở của toàn platform.

## Baseline đã xác nhận — không cần chốt lại

- Final PoC bao gồm toàn scope được duyệt; tuần 1 ưu tiên một hero flow, không thu hẹp toàn dự án vào flow đó.
- Flow GSM: routine 9h → Agent 1 báo headline fixture → vận hành hỏi tiếp → coordinator giao hai specialist SharePoint/KB → tổng hợp → human approval → tạo task và notification HR thật trong cAI, dừng tại đó.
- Dữ liệu demo là fixture; SharePoint connector và RAG ingestion/embedding/retrieval phải chạy thật. SharePoint cung cấp số liệu; KB cung cấp định nghĩa, diễn giải và evidence.
- Stack chính: React/TypeScript/Vite/npm; Python/FastAPI/Pydantic/uv; LangGraph; PostgreSQL; OpenAI. Testing: Vitest + React Testing Library, pytest, Playwright; không thêm lint/formatter.
- Quyền thực thi giới hạn bởi requester hiện tại ∩ agent ∩ task scope. Delegation không tăng quyền; specialist muốn nhờ specialist khác phải qua coordinator.
- Approval chỉ dành cho human, về human trực tiếp giao việc theo chuỗi; chỉ chuyển lên cấp trên khi human chủ động yêu cầu. Approval không tự cấp thêm quyền dữ liệu.
- Shared VM, computer use và teach-by-demo ngoài scope. Teams gateway vẫn thuộc platform; tự động theo dõi Teams group chat đã loại bỏ.

## P01 — Task, run và conversation

Review: Project Lead + BE + AI; FE tham gia hành vi chat. Nguồn: [Spec 003](docs/specs/003-execution-state.md), [Spec 004](docs/specs/004-api-events.md).

- [ ] **P01.1** Chat thường và routine alert có run nhưng không tự tạo task trên board; `run.task_id` nullable.
- [ ] **P01.2** Follow-up điều tra tạo một task điều tra; Agent 1, coordinator và hai specialist có run riêng, cùng thuộc task này.
- [ ] **P01.3** Delegation tạo assignment + child run, không tự tạo thêm task trên board.
- [ ] **P01.4** Sau approval tạo task HR riêng, liên kết task điều tra; task HR giữ `open`, không có run xử lý tiếp trong demo.
- [ ] **P01.5** Mỗi conversation chỉ có một top-level turn đang active. Request mới nhận conflict; child run và human reply/approval cần cho run hiện tại vẫn được tiếp nhận.
- [ ] **P01.6** API nhận `intent: chat|work`; FE đề xuất cách người dùng thể hiện intent, không tự suy mọi tin nhắn thành work task.

Trade-off cần review: giới hạn một turn giúp state đơn giản nhưng người dùng chưa thể gửi nhiều yêu cầu chạy đồng thời trong cùng conversation.

## P02 — API, event và cập nhật UI

Review: BE + FE + AI + DEVOPS, Project Lead duyệt. Nguồn: [Spec 004](docs/specs/004-api-events.md).

- [x] **P02.1** Duyệt HTTP routes, command/response fields, enums và error contract v1 trong Spec 004 cho messages, tasks, runs, approvals, notifications.
- [x] **P02.2** Pydantic backend là nguồn schema; sinh OpenAPI/JSON Schema cho consumers, không duy trì bản schema thứ hai bằng tay. Chốt công cụ 18/09, chưa duyệt: script FastAPI native xuất `contracts/openapi.json` (event schemas qua `app.webhooks`), FE dùng `openapi-typescript` types-only.
- [x] **P02.3** Mutation dùng `Idempotency-Key`; cùng key khác payload trả conflict. Version/revision ngăn ghi đè và áp dụng approval cũ.
- [x] **P02.4** Async request trả `202 Accepted`; UI phân biệt đã nhận request với đã hoàn thành effect. Tuần 1: phân biệt bằng event/record xuất hiện sau (không có field trạng thái trên receipt); không có event failure — UI giữ "đang áp dụng" đến khi resnapshot.
- [x] **P02.5** Tuần 1 dùng SSE cho cập nhật UI: một stream theo viewer, server lọc quyền, bootstrap snapshot rồi subscribe; snapshot GET giữ làm fallback, không polling nền; WebSocket/broker ngoài scope. Auth stream chốt trước khi triển khai.
- [x] **P02.6** Envelope event v1 là wire format của SSE tuần 1: strip `org_id` trên wire, payload refs-only (`approval.decided` kèm `choice`), sequence per-aggregate để phát hiện gap; không event store/replay tuần 1 — reconnect luôn resnapshot. Chưa chọn broker.

Trade-off cần review: SSE cho UI live ở hero flow nhưng thêm auth stream, replay/reconnect và rủi ro proxy trước deadline 22/09; fallback snapshot bắt buộc. Heartbeat/backoff/cursor lifetime chưa chốt (T08).

## P03 — Harness state, checkpoint và effect

Review: AI + BE, Project Lead duyệt. Nguồn: [Spec 003](docs/specs/003-execution-state.md).

- [ ] **P03.1** Mỗi run dùng một LangGraph thread: `thread_id = run_id`, namespace theo org; lưu checkpoint ở PostgreSQL.
- [ ] **P03.2** Duyệt logical records, ID/linkage, dedupe keys và state tối thiểu của Spec 003 trước khi tạo schema/migration.
- [ ] **P03.3** Run states: `queued`, `running`, `waiting_children`, `waiting_human`, `succeeded`, `failed`, `cancelled`; wait reason phân biệt approval/access/input.
- [ ] **P03.4** Resume sau wait/crash tiếp tục cùng run; explicit retry của run terminal tạo run mới có liên kết run cũ.
- [ ] **P03.5** Ghi parent outcome, assignment và pending dispatch trước khi chạy child. Parent chờ children; kết quả lưu theo assignment ID.
- [ ] **P03.6** Coordinator công bố report/request approval; Agent 1 nhận receipt và không phát lại cùng final report.
- [ ] **P03.7** Dùng durable pending effect, receipt và reconciliation để phục hồi; không coi checkpoint tự bảo đảm effect không bị lặp.
- [ ] **P03.8** `CreateHRHandoff` tạo HR task + notification record + receipt trong cùng PostgreSQL transaction; chỉ báo thành công sau commit.
- [ ] **P03.9** Task states: `open → in_progress → waiting → completed|failed|cancelled`; root workflow owner tổng hợp, child không tự complete task. Reject chuyển HR kết thúc task điều tra với kết quả “không chuyển việc”.

Các lựa chọn này cần chốt trước persistence/resume. Worker deployment, claim/lease và giới hạn chạy vẫn nằm trong bảng cấu hình bên dưới.

## P04 — Cách chạy showcase tuần 1

Review: Project Lead + FE + BE + DEVOPS. Nguồn: [Spec 002](docs/specs/002-gsm-week1.md).

- [ ] **P04.1** Web app là kênh showcase tuần 1; Teams gateway giữ trong final scope nhưng không chặn hero flow đầu tiên.
- [ ] **P04.2** Headline đi qua fixture adapter có nhãn mô phỏng và citation tới fixture; chưa cần live crawler VnExpress.
- [ ] **P04.3** Cho phép kích routine để rehearsal, dùng cùng execution path và policy với routine 9h.
- [ ] **P04.4** Chuẩn bị routine, agent config và demo bằng seed/setup có kiểm soát; chưa cần hoàn thành mọi màn hình cấu hình để chạy flow đầu tiên.
- [ ] **P04.5** Duyệt acceptance A01–A06 và các nhánh cơ bản trong Spec 002 làm tiêu chí bàn giao tuần 1.

Điểm dừng đã chốt: HR nhận task/notification, không xử lý tiếp. Seed/setup không được bypass authorization hay thay output thực bằng nội dung hardcode trên UI.

## P05 — Policy framework

Review: Project Lead + BE + AI + DEVOPS. Nguồn: [Spec 005](docs/specs/005-policy-framework.md), [quyết định policy đã chốt](docs/decisions/policy-framework-decisions.md).

- [ ] **P05.1** Tách trusted context resolver, policy repository, evaluator, enforcement points, approval service và audit theo boundary Spec 005. Chốt hiện thực 18/09, chưa duyệt: sáu thành phần là Python module in-process trong `backend/governance/`, evaluator tự viết mỏng swap-sang được, không policy engine và không decision cache tuần 1; từ attachment RBAC cũ chỉ nhập bốn hành vi, phần còn lại loại trừ tường minh.
- [ ] **P05.2** Dùng interface chung `authorize(context_ref, action, resource_ref, payload_digest?)`; trả authorization, approval requirement, reason, obligations và policy version. Chốt semantics 18/09, chưa duyệt: `context_ref` là handle nội bộ của resolver, không tham số principal; `payload_digest` bắt buộc cho action effect theo registry (canonical form); `approval` không phải obligation, obligations khởi điểm rỗng; lỗi trả deny + `reason_code` namespace `policy.*`, không throw; audit bền — effect action ghi cùng transaction với effect intent. Khóa cùng vòng P05.3 (action/resource names).
- [ ] **P05.3** Duyệt ExecutionContext/action names và enforcement points tại API, admission/delegation, context, SharePoint/KB, output/effect, approval/HR handoff. Chốt 18/09, chưa duyệt: `run_id`/`config_version` optional cho human-only context; không tạo bảng ExecutionContext; child run giữ task_scope_ref gốc, thu hẹp qua allowed refs trên assignment; `run.read` kế thừa `task.read`/`conversation.read`, stream lọc per-event; registry + matrix là một policy document versioned; mapping routes/commands → 11 action với effect set 6 action (digest bắt buộc).
- [ ] **P05.4** Approval bind đúng payload, recipient và revision; sửa nội dung tạo revision mới và xin duyệt lại. `approved` khác `applied`. Chốt 18/09, chưa duyệt: approval bind (proposal_id, revision, digest, recipient) — recipient nằm trong canonical payload; approver đọc đủ payload qua `approval.read` (condition actor = approver_ref); chỉ Runtime tạo revision sau `revise`, approve không carry-over; không thêm state `applied` — đọc từ effect receipt; dispatch qua hai gate binding + authorization, mismatch/hết hạn → `policy.missing_grant`; thêm `expires_at`, không revoke tuần 1; `approval.decide` luôn `not_required`; decision chỉ nhận từ approver hiện hành.
- [ ] **P05.5** Kiểm quyền hiện hành trước effect/resume; thiếu trusted context hoặc evaluator lỗi thì chặn. Access-help request không thay executable approval. Chốt 18/09, chưa duyệt: kiểm lại quyền tại ba thời điểm — mọi fetch re-authorize (không cache verdict), effect dispatch hai gate binding + authorization, resume sau access-help re-run đúng check đã fail (không quét tổng); access-help là notification + `wait_reason = access`, không phải proposal, không có lệnh approve vượt deny; fail-closed dùng `policy.context_unresolved`/`policy.evaluator_error`, không thêm reason code.
- [ ] **P05.6** Tuần 1 chỉ xây permission matrix cho actor/resource demo; chưa xây toàn catalog role doanh nghiệp hoặc edge case policy nâng cao. Chốt 18/09, chưa duyệt: matrix demo là phần demo-matrix của policy document versioned (đổi matrix bump `policy_version`); grant liệt kê subject/action/resource cụ thể, không wildcard phòng ban/workspace; owner điền giá trị, chain review ký trên giá trị.
- [ ] **P05.7** Kiểm quyền nhận nội dung của HR; approval của vận hành không tự cho HR truy cập mọi source hoặc toàn conversation. Chốt 18/09, chưa duyệt — chọn phương án (a): approval/handoff không cấp quyền mới; HR chỉ đọc được những gì đã có quyền theo matrix, handoff check bằng context HR trên từng ref, thiếu quyền cả handoff fail trước transaction → access-help; approved payload chứa nội dung tóm tắt đủ HR xử lý, source refs chỉ render khi HR có quyền.

Nguyên tắc requester ∩ agent ∩ scope và human-only approval đã xác nhận; các mục trên là cách hiện thực cần review. Chưa chọn OPA hoặc policy engine khác.

## P06 — Dataset, RAG và nội dung output

Review: Project Lead + AI + DEVOPS + TESTING, BE review contract. Nguồn: [Spec 006](docs/specs/006-demo-data.md).

- [ ] **P06.1** Fixture số liệu aggregate theo ngày × khu vực × metric; chưa cần danh tính từng tài xế.
- [ ] **P06.2** Duyệt source/result schemas của Spec 006: SourceRef, MetricDefinition/Row/Query/Result, KnowledgeDocument, Chunk, KnowledgeResult và Evidence.
- [ ] **P06.3** SharePoint số liệu: fetch → parse/validate → tính toán xác định → trả source/row refs; không dùng semantic search để cộng tổng.
- [ ] **P06.4** KB: ingest → chunk/embed/index → retrieval theo quyền → citation. Giữ source/version/access mapping tới từng chunk.
- [ ] **P06.5** Tuần 1 full ingest fixture set có version, kiểm rồi publish index generation; incremental ingestion nâng cao để sau.
- [ ] **P06.6** Report tách observations, hypotheses, limitations, recommended action và sources; không tự lưu thành persistent memory/skill trong hero flow.
- [ ] **P06.7** HR task chỉ nhận payload cần thiết đã được duyệt; không copy toàn conversation.
- [ ] **P06.8** Validate null/missing, duplicate, unit, grain và source version; không tự sửa dữ liệu để khớp con số mong muốn. TESTING tạo reference độc lập với pipeline.

Trước dataset/prompt/eval, phải raise lại [lưu ý thuật ngữ và bằng chứng demo](docs/decisions/week1-gsm-demo-reminders.md). Các số 30.000/2.000 là minh họa, chưa phải expected result.

## Thông tin và lựa chọn còn thiếu

Các mã T dưới đây chỉ dùng trong checklist này, không thay Q01–Q12 của scope. Owner trong bảng là nhóm chuẩn bị đề xuất; Project Lead và leads review trước khi áp dụng. Không điền default hoặc secret để đóng blocker.

| Chốt | Mã | Cần quyết định/cung cấp | Nhóm chuẩn bị | Cần trước |
| --- | --- | --- | --- | --- |
| [ ] | T01 | Metric: nghỉ việc/nghỉ làm/không hoạt động; population, grain, đơn vị, vùng, date window, baseline, công thức, ngưỡng anomaly | Project Lead + TESTING | Dataset, prompt, expected answer |
| [ ] | T02 | Mưa lụt chỉ là giả thuyết hay có fixture evidence đủ để kết luận; phạm vi claim được phép | Project Lead + AI/TESTING | KB corpus và eval |
| [ ] | T03 | Timezone routine, cách rehearsal/reset, xử lý occurrence bị bỏ lỡ | BE + DEVOPS | Routine demo |
| [ ] | T04 | Demo accounts, conversation/source/resource scope, approver và nội dung HR được nhận | Project Lead + BE/DEVOPS | Policy matrix và E2E |
| [ ] | T05 | SSO setup; SharePoint tenant/site/library/allowlist, delegated hay app-only, scopes/consent/grants và kiểm access thực tế | BE + DEVOPS | Kết nối môi trường thật |
| [ ] | T06 | Model/config/version, embedding model/version/dimension; parser, file format, chunking và vector backend | AI + BE/DEVOPS | Model call và RAG ingestion |
| [ ] | T07 | SQL driver/ORM/migration, worker deployment/claim/lease, PostgreSQL setup, artifact/raw trace storage và env/runbook | BE + AI/DEVOPS | Persistence và chạy tích hợp |
| [ ] | T08 | Budget, model/tool/run timeout, retry, approval wait, SSE heartbeat/reconnect backoff; lease TTL, retention, dedupe/cursor lifetime theo cơ chế được chọn | BE + AI/DEVOPS | Chạy và kiểm failure/recovery |
| [ ] | T09 | Dataset/reference, graders, số lần chạy và pass thresholds cho harness, prompt/team template, retrieval và grounded answer | AI + TESTING | Báo cáo eval/acceptance |
| [ ] | T10 | Khi một specialist thất bại/thiếu evidence: dừng điều tra hay cho human review báo cáo chưa đầy đủ; có cho chuyển HR không | Project Lead + AI/BE | Nhánh thiếu dữ liệu |

Không cần giải quyết toàn bộ edge case production để bắt đầu. Chốt dependency của từng task, ghi blocker cho phần còn thiếu; không dùng mock/unit test thay bằng chứng SharePoint/RAG thật.

## Cách ghi quyết định

Sau khi được duyệt, đánh dấu mục tương ứng và ghi: `Mã — lựa chọn cuối — người duyệt — ngày — link spec/ADR đã cập nhật`. Quyết định khác proposal phải sửa spec liên quan trước khi giao code; không chỉ tick checkbox.

Chưa có quyết định mới nào được ghi nhận qua việc tạo file này. Hai guide giao việc riêng AI + TESTING và DEVOPS không nằm trong lần publish này.
