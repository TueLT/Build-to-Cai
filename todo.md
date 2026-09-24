# TODO — Các proposal cần chốt

> **Superseded 24/09/2026** bởi [ADR 009](docs/decisions/009-platform-first-scope-reset.md) và [Scope v1.0](docs/scope.md). Giữ lại làm lịch sử; không dùng làm kế hoạch hiện hành.

> Cập nhật 19/09/2026 · Project Lead đã duyệt hướng sửa và yêu cầu cập nhật/approve PR #6. Deadline tuần 1: 22/09/2026.

Checklist đánh dấu hướng đã duyệt, không xác nhận implementation hoặc mọi thông số đã đủ. Quyết định: [ADR 004](docs/decisions/004-week1-contract-alignment.md) ngày 19/09 và [P01/P03/P04/P06](docs/decisions/p01-p03-p04-p06-decisions.md) ngày 18/09. Người duyệt: Project Lead trong hội thoại; không thay approval của team lead trên GitHub. P01.6 còn chi tiết mở, T01–T10 chưa tự được đóng.

Nguồn hiện hành: [spec index](docs/specs/README.md), [scope](docs/scope.md), [roadmap](roadmap.md). Hai review 18/09 đã superseded. Không dùng checklist thay field-level contract/acceptance của task triển khai.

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

- [x] **P01.1** Chat thường và routine alert có run nhưng không tự tạo task trên board; `run.task_id` nullable.
- [x] **P01.2** Follow-up điều tra tạo một task điều tra; Agent 1, coordinator và hai specialist có run riêng, cùng thuộc task này.
- [x] **P01.3** Delegation tạo assignment + child run, không tự tạo thêm task trên board.
- [x] **P01.4** Sau approval tạo task HR riêng, liên kết task điều tra; task HR giữ `open`, không có run xử lý tiếp trong demo.
- [x] **P01.5** Một top-level request active/conversation; request mới vào FIFO bền. Wait giữ slot; reply/approval hiện tại đi thẳng vào run. Terminal giải phóng slot; queued request có thể hủy, sửa bằng hủy/gửi mới.
- [x] **P01.6** Đã duyệt hướng backend/runtime phân loại command hoặc prompt thường; FE không bắt chọn chat/work. **Tuần 1 (19/09):** task điều tra chỉ tạo khi agent top-level trả outcome `delegate`; chat thường là run không task; không cần command grammar. Grammar để sau. Tool call không tự tạo board task.

Trade-off đã chọn: một top-level active giúp state rõ; request sau chờ FIFO kể cả khi request trước đang chờ human. Queue capacity/timeout vẫn cần cấu hình.

## P02 — API, event và cập nhật UI

Review: BE + FE + AI + DEVOPS, Project Lead duyệt. Nguồn: [Spec 004](docs/specs/004-api-events.md).

- [x] **P02.1** Duyệt hướng contract Spec 004: discovery conversation/task, queue/reply, full approval payload, handoff status và mark-read. Owner khóa final field/enum/serializer trước implementation.
- [x] **P02.2** Pydantic là schema source; REST qua FastAPI OpenAPI, SSE event JSON Schema riêng; không dùng app.webhooks. FE REST dùng openapi-typescript types-only, event typegen còn chọn/pin.
- [x] **P02.3** Mutation dùng Idempotency-Key; bỏ client_message_id. Cùng accepted key khác payload trả conflict, không xóa key cũ; replay kiểm current access. Version/revision và canonical serializer có contract tests.
- [x] **P02.4** 202 là accepted; FE đọc durable request/run/handoff status. Handoff pending/waiting_access/succeeded/failed; không chờ notification riêng HR hoặc coi mọi message.created là completion.
- [x] **P02.5** Fetch-based SSE Authorization header: subscribe ready → buffer → snapshot → reconcile; reconnect replay theo stream cursor, hết hạn thì bootstrap. Không frontend background polling/WebSocket/broker.
- [x] **P02.6** Business mutation + PostgreSQL outbox cùng transaction; durable delivery cursor của events đã commit, retained replay; dedupe event_id, current viewer authorization cả metadata. Không suy loss từ sequence khác aggregate.

Trade-off đã chọn: outbox/replay thêm bảng và dispatcher PostgreSQL để không mất update khi crash/reconnect. Retention, heartbeat/backoff, cursor và slow-client limits còn T08.

## P03 — Harness state, checkpoint và effect

Review: AI + BE, Project Lead duyệt. Nguồn: [Spec 003](docs/specs/003-execution-state.md).

- [x] **P03.1** Mỗi run dùng một LangGraph thread: `thread_id = run_id`, namespace theo org; lưu checkpoint ở PostgreSQL.
- [x] **P03.2** Duyệt logical records/ID/linkage/dedupe/state của Spec 003; BE/AI phải rà physical fields, constraints và migration trước database. Bổ sung queue request, execution scope, expires_at, handoff và outbox.
- [x] **P03.3** Run states: `queued`, `running`, `waiting_children`, `waiting_human`, `succeeded`, `failed`, `cancelled`; wait reason phân biệt approval/access/input.
- [x] **P03.4** Resume sau wait/crash tiếp tục cùng run; explicit retry của run terminal tạo run mới có liên kết run cũ.
- [x] **P03.5** Ghi parent outcome, assignment và pending dispatch trước khi chạy child. Parent chờ children; kết quả lưu theo assignment ID.
- [x] **P03.6** Coordinator công bố report/request approval; Agent 1 nhận receipt và không phát lại cùng final report.
- [x] **P03.7** Dùng durable pending effect, receipt và reconciliation để phục hồi; không coi checkpoint tự bảo đảm effect không bị lặp.
- [x] **P03.8** CreateHRHandoff commit HR task + notification record + receipt + handoff succeeded + outbox cùng PostgreSQL transaction; binding/caller/recipient checks trước effect.
- [x] **P03.9** Task states: `open → in_progress → waiting → completed|failed|cancelled`; root workflow owner tổng hợp, child không tự complete task. Reject chuyển HR kết thúc task điều tra với kết quả “không chuyển việc”.

Hướng đã duyệt; chi tiết triển khai vẫn phải review trước persistence/resume. Worker deployment, claim/lease và giới hạn chạy vẫn nằm trong bảng cấu hình bên dưới.

## P04 — Cách chạy showcase tuần 1

Review: Project Lead + FE + BE + DEVOPS. Nguồn: [Spec 002](docs/specs/002-gsm-week1.md).

- [x] **P04.1** Web app là kênh showcase tuần 1; Teams gateway giữ trong final scope nhưng không chặn hero flow đầu tiên.
- [x] **P04.2** Headline đi qua fixture adapter có nhãn mô phỏng và citation tới fixture; chưa cần live crawler VnExpress.
- [x] **P04.3** Làm và demo Set routine/schedule profile: tạo/sửa lịch/timezone/task/agent, bật/tắt, chạy thử cùng execution/policy path, xem lần chạy trước/tiếp theo.
- [x] **P04.4** Hoàn thiện cấu hình phục vụ showcase: agent name/description/role/instructions/skills/tools và delegation hợp lệ; draft/apply theo policy, pin config cho run. Spec 007; seed không thay UI, không mở rộng toàn Studio/platform.
- [x] **P04.5** A01–A06 đã duyệt; thêm kiểm config C01–C04 và queue/SSE/handoff/revoked access theo Spec 002/007. Không coi acceptance là đã pass.

Điểm dừng đã chốt: HR nhận task/notification, không xử lý tiếp. Seed/setup không được bypass authorization hay thay output thực bằng nội dung hardcode trên UI.

## P05 — Policy framework

Review: Project Lead + BE + AI + DEVOPS. Nguồn: [Spec 005](docs/specs/005-policy-framework.md), [quyết định policy đã chốt](docs/decisions/policy-framework-decisions.md).

- [x] **P05.1** Sáu module Python in-process trong governance, evaluator mỏng sau contract; không OPA/Cedar/OpenFGA/service riêng hay decision cache tuần 1.
- [x] **P05.2** authorize(context_ref, action, resource_ref, payload_digest?) trả authorization/approval/reason/obligations và audit metadata; current access, fail-closed, effect audit + intent bền.
- [x] **P05.3** ExecutionContext dùng execution_scope_ref cho chat/routine/work; human read không giả task/run. In-process handle không serialize vào worker; resolver dựng lại từ durable refs. Registry/action mapping mở rộng cho API thực tế.
- [x] **P05.4** Approval bind full payload/recipient/revision/digest/expiry; human đọc đúng payload. Thay nội dung phải revision mới; approved khác handoff succeeded. expires_at chưa chọn số.
- [x] **P05.5** Dispatch kiểm binding + caller authority (requester/agent/scope) + recipient access riêng. Recheck dequeue/resume/read/effect; access-help không có nút approve vượt deny.
- [x] **P05.6** Matrix demo versioned, grant cụ thể theo actor/action/resource; owner phải điền giá trị. Không tự dựng catalog role enterprise hoặc wildcard toàn workspace.
- [x] **P05.7** HR thiếu quyền nhận nội dung/evidence trước handoff → chặn toàn bộ. Read sau handoff kiểm derived content theo provenance; không chỉ ẩn link để lộ summary. source_task_id chỉ provenance, không mở access.

Nguyên tắc requester ∩ agent ∩ scope và human-only approval đã xác nhận; các mục trên là cách hiện thực cần review. Tuần 1 dùng evaluator Python; đổi engine cần quyết định riêng.

## P06 — Dataset, RAG và nội dung output

Review: Project Lead + AI + DEVOPS + TESTING, BE review contract. Nguồn: [Spec 006](docs/specs/006-demo-data.md).

- [x] **P06.1** Fixture số liệu aggregate theo ngày × khu vực × metric; chưa cần danh tính từng tài xế.
- [x] **P06.2** Duyệt source/result schemas của Spec 006: SourceRef, MetricDefinition/Row/Query/Result, KnowledgeDocument, Chunk, KnowledgeResult và Evidence.
- [x] **P06.3** SharePoint số liệu: fetch → parse/validate → tính toán xác định → trả source/row refs; không dùng semantic search để cộng tổng.
- [x] **P06.4** KB: ingest → chunk/embed/index → retrieval theo quyền → citation. Giữ source/version/access mapping tới từng chunk.
- [x] **P06.5** Full ingest bộ fixture/tài liệu demo giới hạn có version, validate rồi publish generation; không chốt/ingest toàn corpus dự án. Incremental nâng cao để sau.
- [x] **P06.6** Report tách observations, hypotheses, limitations, recommended action và sources; không tự lưu thành persistent memory/skill trong hero flow.
- [x] **P06.7** HR task chỉ nhận payload cần thiết đã được duyệt; không copy toàn conversation.
- [x] **P06.8** Validate null/missing, duplicate, unit, grain và source version; không tự sửa dữ liệu để khớp con số mong muốn. TESTING tạo reference độc lập với pipeline.

Trước dataset/prompt/eval, phải raise lại [lưu ý thuật ngữ và bằng chứng demo](docs/decisions/week1-gsm-demo-reminders.md). Các số 30.000/2.000 là minh họa, chưa phải expected result.

## Thông tin và lựa chọn còn thiếu

Các mã T dưới đây chỉ dùng trong checklist này, không thay Q01–Q12 của scope. Owner trong bảng là nhóm chuẩn bị đề xuất; Project Lead và leads review trước khi áp dụng. Không điền default hoặc secret để đóng blocker.

| Chốt | Mã | Cần quyết định/cung cấp | Nhóm chuẩn bị | Cần trước |
| --- | --- | --- | --- | --- |
| [ ] | T01 | **Kịch bản demo, không chặn platform (19/09); Project Lead soạn sau.** Metric: nghỉ việc/nghỉ làm/không hoạt động; population, grain, đơn vị, vùng, date window, baseline, công thức, ngưỡng anomaly | Project Lead + TESTING | Dataset, prompt, expected answer |
| [ ] | T02 | **Kịch bản demo, không chặn platform (19/09).** Mưa lụt chỉ là giả thuyết hay có fixture evidence đủ để kết luận; phạm vi claim được phép | Project Lead + AI/TESTING | KB corpus và eval |
| [ ] | T03 | **Đã chốt 19/09:** timezone `Asia/Ho_Chi_Minh`; tập dượt bằng chạy thử (P04.3) cùng execution path; occurrence bị lỡ ghi `skipped`, không chạy bù. **Còn mở:** cách reset dữ liệu demo | BE + DEVOPS | Routine demo |
| [ ] | T04 | **Platform-first (19/09):** không chặn platform; Project Lead tự setup tài khoản/agent/grant qua cấu hình khi platform chạy được. Demo accounts, conversation/source/resource scope, approver và nội dung HR được nhận | Project Lead + BE/DEVOPS | Policy matrix và E2E |
| [ ] | T05 | SSO setup; SharePoint tenant/site/library/allowlist, delegated hay app-only, scopes/consent/grants và kiểm access thực tế | BE + DEVOPS | Kết nối môi trường thật |
| [ ] | T06 | **Đã chốt 19/09 ([ADR 005](docs/decisions/005-persistence-and-rag-stack.md)):** vector backend pgvector; OpenAI chat/embedding pin snapshot ID + dimension trong config manifest. **Còn mở:** tên model/embedding cụ thể, parser, file format, chunking | AI + BE/DEVOPS | Model call và RAG ingestion |
| [ ] | T07 | **Đã chốt 19/09 ([ADR 005](docs/decisions/005-persistence-and-rag-stack.md)):** psycopg 3, SQLAlchemy 2.0 Core, Alembic, claim bằng `FOR UPDATE SKIP LOCKED`, worker process riêng, artifact/trace tạm trong PostgreSQL. **Còn mở:** PostgreSQL setup, lease TTL, env/runbook | BE + AI/DEVOPS | Persistence và chạy tích hợp |
| [ ] | T08 | **Đã chốt 19/09:** output có claim không nguồn → trả lỗi validation cho model sửa **1 lần**, vẫn sai thì run `failed` (`unsupported_claim`). **Còn mở:** budget, model/tool/run timeout, retry, approval wait, queue capacity, SSE heartbeat/reconnect backoff/slow-client limits; lease TTL, outbox retention, dedupe/cursor lifetime theo cơ chế được chọn | BE + AI/DEVOPS | Chạy và kiểm failure/recovery |
| [ ] | T09 | Dataset/reference, graders, số lần chạy và pass thresholds cho harness, prompt/team template, retrieval và grounded answer | AI + TESTING | Báo cáo eval/acceptance |
| [x] | T10 | **Đã chốt 19/09:** thiếu nhánh số liệu (SharePoint) → không cho chuyển HR, chỉ báo lại requester; thiếu nhánh KB → vẫn cho duyệt, payload ghi rõ phần chưa xác minh trong `limitations[]` | Project Lead + AI/BE | Nhánh thiếu dữ liệu |

Không cần giải quyết toàn bộ edge case production để bắt đầu. Chốt dependency của từng task, ghi blocker cho phần còn thiếu; không dùng mock/unit test thay bằng chứng SharePoint/RAG thật.

## Ưu tiên và quyết định Project Lead ngày 19/09

- Giữ nguyên phạm vi review 22/09; không dời SSE/queue/config sang tuần 2.
- **Platform-first:** xây platform tổng quát trước; tài khoản, agent và kịch bản cụ thể do Project Lead cấu hình sau. T01/T02/T04 không chặn platform.
- Tập trung **backend skeleton và harness**. UI do Project Lead làm riêng; PR #7 tạm hoãn, chưa chốt UI library.
- Agent config có `model_ref` chọn từ model catalog có pin snapshot (Spec 007); đổi model tạo config version mới.
- Kiểu dữ liệu dùng chung (`SourceRef`, `ProposalStatus`…) gom về một package domain chung sau khi merge contract/policy/harness; `harness` và `governance` không import từ `api`.
- Nhận diện tạm cho local (`X-Dev-User`, chỉ khi `CAI_DEV_IDENTITY=1` và `CAI_ENV=local|test`) thay cho SSO đang chờ T05; Project Lead duyệt 20/09. Phải xóa khi có SSO thật.
- Quy ước resource của grant (`task:<người nhận>`, `approval:<người duyệt>`) và cách dẫn xuất execution scope từ giao grant requester ∩ agent là **đề xuất**, cần chốt cùng registry ở T04.
- Chưa có vòng resume run sau khi human trả lời input wait (`POST /runs/{id}/replies` ghi bền nhưng worker mới chỉ resume approval); và graph chưa sinh được input wait. Cần task tiếp theo.
- Pagination chưa có default/max nên `GET /conversations` và `GET /conversations/{id}/messages` không truyền `limit` sẽ trả toàn bộ phần viewer được phép đọc (lệch Spec 004 §2). Chốt con số ở T08 là xử lý được.
- Bất đối xứng quyền: `POST /conversations/{id}/messages` và `GET /conversations/{id}/requests` chỉ kiểm membership, trong khi route mới kiểm cả membership lẫn policy grant. Cần đồng bộ (sẽ phải thêm grant vào policy demo).
- Schema DB: migration đầu tiên là đề xuất schema, BE/AI review trong PR (cách B, Project Lead duyệt 19/09). Test cần PostgreSQL chạy local, không thêm vào CI; CD hoãn tới khi chọn nơi deploy.
- `SourceRef` vẫn còn hai bản (`api` và `harness`); gom về `domain` khi thống nhất field `locator` giữa contract và harness.
- Canonical digest chuẩn hóa Unicode NFC trước khi tính (Project Lead duyệt 19/09) để cùng nội dung tiếng Việt luôn cùng digest. `agent.execute` là loại `execution`: kiểm requester ∩ agent ∩ scope, **không** cần digest vì không có nội dung được human duyệt trước; mọi effect phía sau (task, notification, report, config apply) vẫn bắt buộc digest (Project Lead duyệt 19/09).

## Cách ghi quyết định

Sau khi được duyệt, đánh dấu mục tương ứng và ghi: `Mã — lựa chọn cuối — người duyệt — ngày — link spec/ADR đã cập nhật`. Quyết định khác proposal phải sửa spec liên quan trước khi giao code; không chỉ tick checkbox.

Nguồn duyệt đã ghi ở đầu file; checkbox không thay field review hoặc runtime evidence. Hai guide giao việc riêng AI + TESTING và DEVOPS không nằm trong lần publish này.

## Cập nhật 20/09 — T08/T04 qua config

- T08: Project Lead duyệt đưa thông số vào config. Đã thêm validation, pagination default 50/max 100, environment cho FE polling hiện tại; xem [ADR 007](docs/decisions/007-runtime-demo-config.md). SSE frontend/reconnect, audit/lease/queue limits vẫn là phần riêng chưa hoàn tất.
- T04: đồng ý bộ demo theo đề xuất; users/grants giữ trong config để sửa. Tài khoản vận hành có grant đọc conversation; negative account không grant. Chưa coi model enterprise/group-chat/SSO là đã chốt; câu “nhưng vẫn để” còn cần người dùng nói rõ nếu có điều kiện bổ sung.
- T05 và T01/T02: vẫn pending, không áp dụng số liệu hay lựa chọn tenant/site/SSO từ proposal.

## Cập nhật 21/09 — F03 tối ưu list task, evidence UI và task status

- GET /api/v1/tasks đẩy membership (requester/assignee) + cursor vào SQL kèm 2 index (migration 0009); policy và source.read vẫn thẩm định từng row của trang, đúng ghi chú ADR 007 "cần tối ưu query khi tăng dữ liệu". Cursor giữ format/kind cũ; requests/notifications vẫn phân trang sau lọc quyền.
- FE ngừng kéo toàn bộ trang mỗi lần SSE bump: `listTasksPage` đọc một trang (default 50/max 100), nút "Tải thêm" theo `next_cursor`. Badge số task chỉ đếm trên trang đã load.
- `TaskDetailPanel` (UI nội dung bàn giao đã duyệt + source refs) được mount vào Inspector; 403/409 hiển thị trạng thái riêng thay vì lỗi kỹ thuật.
- Producer `task.status_changed`: root run (có `task_id`, không phải child) điều phối task theo P03.9 trong cùng transaction qua `PgRunStore.update` + outbox. Task HR không có run nên giữ `open` (demo dừng ở đó); hiện chưa có loại task nào khác nên trigger tự nhiên chờ investigation task (P01.6).
- Task điều tra (P01.2/P01.6, cập nhật muộn trong ngày): `PgInvestigationTaskSink` tạo đúng một task khi agent top-level trả outcome `delegate` và delegation được admit, gắn `runs.task_id` nên producer trên có trigger tự nhiên; delegation vẫn không tạo task riêng (P01.3), chat thường vẫn không có task (P01.1). Config demo thêm grant `task.read` trên `task:<agent>` cho user-van-hanh (thiếu grant là requester không thấy task của mình, cả list lẫn SSE); task HR liên kết task điều tra qua `source_task_id` lấy từ run row. FE "Giao việc mới" luôn mở chat mới thay vì tái dụng hội thoại đang mở. Test phần này đã viết nhưng chưa chạy (chọn review thủ công trực tiếp); xem docs/implementation/tasks-tab-list-and-status.md §5.
- Chi tiết: docs/implementation/tasks-tab-list-and-status.md. Chưa đụng: T01–T05, contract API, POST /tasks (không tồn tại), requests/notifications lists.
