# Ranh giới module và contract chung

> Cập nhật 19/09/2026. Đây là logical boundary; contract tuần 1 theo Spec 002–007 và ADR 004. Queue FIFO, SSE/outbox/replay đã chọn; physical SQL schema/worker topology còn cần review. Không tự thêm Redis. Liên quan: [Scope](scope.md), [Domain model](domain-model.md), [Architecture](architecture.md).

## 1. Hiện trạng và phạm vi

Repo hiện có development scaffold: React gọi `/api/health` của FastAPI, LangGraph smoke graph và test/CI cơ bản. Các phần nghiệp vụ dưới đây là target design. Folder không tương đương service; contract nội bộ có thể là Python interface thay HTTP khi ở cùng process. Lựa chọn topology cần ADR riêng.

Code sản phẩm ở `apps/web` và `backend`; `contracts`, `configs`, `evals`, `tests`, `infra` là phần first-party hỗ trợ. Dependency, virtualenv, build output và test report không phải architecture implementation để audit. Không có design.json hiện hành trong repo cho vòng review này; doc Markdown được viết theo scope người dùng yêu cầu.

## 2. Owner logic và boundary

| Module | Chịu trách nhiệm / ghi dữ liệu gì | Không làm thay module khác | Nhóm phối hợp |
| --- | --- | --- | --- |
| Web app | Input, trình bày workspace/chat/task/config/approval/evidence | Không tự quyết quyền hoặc ghi DB; không coi local state là run truth | FE |
| Teams gateway | Verify inbound activity theo adapter, map trusted identity/correlation, chuyển request/reply | Không monitor group chat; không bypass Task Services/Governance | DEVOPS + BE |
| Task Services | Task, conversation/message, routine/occurrence và intake human response | Không thay Runtime suy luận; không tự gán terminal run state | BE |
| Registry/configuration | Agent/config version, template/quan hệ được lưu; tham chiếu skills/tools | Không cấp quyền chỉ vì user kéo edge/gắn tool | BE; FE/AI dùng contract |
| Coordination | Admission, run/assignment/wait lifecycle, durable dispatch/resume, delegation parent/child | Không tự đóng vai coordinator LLM hoặc trực tiếp gọi provider tool tùy ý | AI + BE |
| Agent Runtime | Context assembly, model/tool loop, structured outcomes, Check/Record/Route | Không tự giả lập identity/grant; không sửa thẳng mọi bảng của module khác | AI |
| Integrations | Catalog/connection/adapter, tool execution, operation/receipt/reconciliation | Không nhận trusted scope từ free-form model output; không gánh workflow lifecycle | DEVOPS + BE |
| Knowledge | Source ingestion, chunk/index, retrieval và evidence provenance | Không coi `authorized` flag chung là quyền của mọi requester | Project Lead primary owner; phân công implementation cần chốt |
| Memory/Skills | Memory lifecycle, skill version/synthesis/validation/publication | Không tự promote toàn bộ trace/history thành memory/skill đã duyệt | Project Lead primary owner; AI/BE phối hợp |
| Governance/Identity | Identity mapping, policy, approval decisions, audit, credential authority | Approval không bỏ qua authorization; prompt không định nghĩa policy đáng tin | Project Lead primary owner; BE/DEVOPS/AI phối hợp |
| Persistence | Adapter, transaction/migration primitives cho owners | Không trở thành module tự quyết mọi state transition | BE; module owners cùng chốt |
| Observability | Thu thập telemetry và đọc projection theo quyền | Không sở hữu nguồn truth thay run/approval/receipt; không trả raw secret/content mặc định | Assignee cụ thể chờ chốt |
| Evaluation | Dataset/case/runner/grader/report và config versions | Không coi report là permission hoặc tự publish skill failed | AI; TESTING kiểm flow |

Harness gồm Coordination + Agent Runtime. Coordinator agent là một agent do Runtime chạy; Integrations là dependency của harness. Đây là boundary đã thảo luận, không khôi phục C6 vì attachment cũ còn nhắc workspace/computer.

## 3. Contract tối thiểu giữa module — đề xuất

Bản cụ thể cho hero GSM: [API/event](specs/004-api-events.md), [execution/state](specs/003-execution-state.md), [policy](specs/005-policy-framework.md), [source/data](specs/006-demo-data.md). Hướng [P01–P06](specs/README.md) đã được Project Lead duyệt theo ADR 004; field-level schema/enum phải được module owners khóa trước implementation. Chưa thay code.

Tên dưới đây là semantic operation để thảo luận, không phải endpoint/schema đã duyệt. BE phối hợp với producer/consumer để chốt một schema source chính trước khi triển khai; không sửa tay hai bản API/database mâu thuẫn.

| Contract | Producer → consumer | Input / output tối thiểu | Durable effect và failure |
| --- | --- | --- | --- |
| SubmitWork | Task Services → Coordination | Trusted requester/scope, trigger/correlation, objective/input refs, selected agent/version nếu có, idempotency identity → accepted receipt/run ref hoặc denial/conflict | Ghi accepted intent trước ack/dispatch; cùng key khác nội dung không được gộp |
| ResolveAgentConfig | Runtime → Registry | Agent ID + config version → instructions, skills/tool selections, lifecycle/config metadata | Missing/suspended/version mismatch phải có outcome; không âm thầm chọn latest |
| Activate / Resume | Coordination → Runtime | Run/assignment ref, config version, permitted execution context, input hoặc saved continuation refs → structured outcome | Worker nhận lặp không tạo outcome/effect mâu thuẫn; fence stale worker theo cơ chế đã chọn |
| ReportOutcome | Runtime → Coordination | Activation/correlation, outcome identity/digest, final/delegate/wait/failure payload → receipt/status | Kiểm schema, source và revision; ghi outcome + lifecycle/pending effect nhất quán trước routing |
| RequestDelegation | Coordinator Runtime → Coordination | Parent identity, target/version, objective, allowed context/evidence, child dedupe identity → child linkage/status | Specialist chỉ đề xuất nhu cầu cho coordinator; policy/record trước child dispatch |
| CheckPermission | Boundary code → Governance | Attested principal/requester, action, resource/scope/version, context → allow/deny và nghĩa vụ | Consumer thực thi đủ nghĩa vụ; PDP unavailable không tự thành allow |
| RequestHuman / Decide | Runtime/services ↔ Governance ↔ Task Services | Proposal/input type, target binding/version, audience/authority, deadline → decision/reply ref | Governance giữ quyết định; Task Services nhận phản hồi; Coordination chờ/resume đúng target |
| CallTool / QueryOperation | Runtime ↔ Integrations | Catalog/version, tool/connection, validated args, attested actor context, effect key → result hoặc operation receipt | Validate/policy/approval, lưu intent, dispatch; timeout có thể uncertain và cần reconciliation |
| RetrieveKnowledge | Runtime ↔ Knowledge | Query + caller scope + constraints → authorized evidence hoặc no-evidence/denied/unavailable theo disclosure | Không trả passage ngoài quyền; source/version/citation và freshness liên hệ được |
| IngestSource | Knowledge ↔ Integrations | Selected source/connection, cursor/version, request identity → fetched changes + ingest job/generation status | Publish generation có semantics; retry/delete/permission change không tạo bản current sai |
| UpdateSession | Runtime → Task Services | Conversation, base revision/message coverage, reply hoặc compaction candidate → committed version/conflict | Message mới/compaction cạnh tranh không bị ghi đè; đây là State, không phải memory Store |
| ProposeMemory / Skill | Runtime/synthesis → Memory/Skills | Content, scope/subject, source refs, version và requested change → draft/accepted/rejected/review ref | Validate/authorize, approval nếu policy yêu cầu; skill synthesis phải review trước publish |
| RecordAudit / EmitTelemetry | Các owner → Audit/Observability | Correlation, actor/action/version/result, safe details → audit receipt hoặc telemetry delivery | Yêu cầu audit durability theo policy phải phân biệt với telemetry best effort |
| RunEvaluation | AI/runner → module/harness cần kiểm | Versioned case/dataset/prompt/team/model/grader → observation/verdict/report ref | Giữ evidence cả thất bại; không cần REST endpoint nếu CLI/job đáp ứng |
| ReadUpdates | UI/gateway → Task Services/projection | Authorized resource/topic + cursor → events hoặc snapshot/resync | Cùng access với resource content; transport/replay cursor phải khớp nơi lưu |

## 4. Trusted context và dữ liệu không đáng tin

**Đề xuất envelope logic:** internal principal, initiating user/service, organization scope, conversation/task/run/assignment correlation khi có, request/effect identity, selected config/version và trace correlation. Không mặc định field nào cũng bắt buộc cho mọi loại request.

Giới hạn authority đã chốt: requester hiện tại ∩ agent ∩ task scope; delegation giữ initiator và không mở quyền. Kiểm trước khi đưa dữ liệu vào context/model. Quyền service credential không thay quyền requester. Approval chỉ human, routing theo chuỗi giao việc; actor giao việc là agent thì chuyển tiếp về human giao task. Xem [policy decisions](decisions/policy-framework-decisions.md) để phân biệt nguyên tắc đã chốt với mapping còn mở.

Identity middleware/Governance tạo trusted identity và mapping sau verification. User, model, source document hoặc webhook payload không được ghi đè chúng. Correlation do client gửi chỉ là reference cần kiểm resource ownership/membership, không phải bằng chứng quyền. Service credential chứng minh service, chưa đủ chứng minh quyền của người mà service hành động thay.

Với Microsoft Entra, profile cụ thể phải quy định loại access token/audience/issuer, tenant cho phép, mapping external `tid/oid` và user/app actor trước khi triển khai. Không dùng email hoặc ID token tùy ý thay token dành cho API. [Microsoft claims validation](https://learn.microsoft.com/en-us/entra/identity-platform/claims-validation).

## 5. Ghi trạng thái và external effect

**Đề xuất ordering:** nhận request → validate/auth → lưu outcome/intent và pending dispatch → ack → thực hiện effect → ghi receipt/final state → publish update. Check/Record/Route là một khối logic nhưng các bước bên trong vẫn có thứ tự này.

Một database transaction có thể bảo vệ các record nội bộ cùng DB; không làm action bên SharePoint/Teams trở thành transaction của PostgreSQL. Nếu chưa có transaction chung giữa modules, cần durable handoff + dedupe/recovery contract được review. Không ép microservice hoặc broker để giải quyết trước khi chọn topology.

| Điểm gián đoạn | Trách nhiệm phải được xác định |
| --- | --- |
| Chưa commit intent | Caller retry cùng key; không được thông báo đã accepted bền vững |
| Commit nhưng chưa dispatch | Coordination/Integrations owner tìm pending work và claim; hai worker không dispatch cạnh tranh cùng effect |
| Provider nhận write nhưng response mất | Integrations giữ uncertain; dùng provider idempotency/read-back hoặc reconciliation được định nghĩa, không suy failed từ timeout |
| Ghi receipt xong nhưng UI chưa nhận | UI đọc lại durable resource/replay, không chạy lại action chỉ vì notification mất |
| Human decision đến trước wait registration | Governance lưu quyết định; Coordination có cơ chế correlate/reconcile để không mất wakeup; cơ chế cụ thể còn chốt |
| Quyền/config/proposal đổi trong lúc chờ | Re-check và xử lý stale/cancel theo policy; không tiếp tục bằng một approval cũ không còn bind target |

Unique constraint là một phần của dedupe, không thay payload comparison, permission check, claim ownership hoặc external reconciliation. Không cam kết exactly-once external effect chỉ bằng một database key.

## 6. HTTP, event và streaming conventions cần thống nhất

- **Acceptance khác completion:** nếu dùng HTTP async, `202` chỉ xác nhận nhận xử lý, không bảo đảm thành công; contract phải có status lookup/correlation. [RFC 9110 §15.3.3](https://www.rfc-editor.org/rfc/rfc9110.html#section-15.3.3).
- **Retry/idempotency:** ghi rõ key bắt buộc ở command nào, scope, payload digest, TTL/retention, original receipt và payload mismatch. Không coi POST tự có tính idempotent. [RFC 9110 §9.2.2](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.2.2).
- **Optimistic updates:** resource mutable cần expected version hoặc cơ chế serialization tương đương; contract trả conflict và hướng đọc lại. Không lạm dụng version làm idempotency key.
- **Errors:** một shape thống nhất hoặc exception khai báo rõ, stable code, request correlation và message an toàn. Chốt validation/conflict/denial semantics; không gửi debug/policy internals cho mọi user.
- **Events:** event ID, schema version, producer, resource/correlation, committed revision/cursor và safe payload. Consumer phải biết event là fact đã ghi hay command đang yêu cầu.
- **Streaming:** fetch-based SSE + PostgreSQL outbox/replay theo Spec 004. Stream cursor là durable delivery order đã commit, khác aggregate version. Subscribe ready/buffer trước GET snapshot; current permission cả replay; không dùng SSE notification HR làm success gate cho requester.
- **Content access:** cùng nội dung phải giữ cùng quyền ở history, live stream, replay, export, artifact download; mất quyền cần chặn đọc tiếp theo policy. Run metadata access không tự cấp transcript access.
- **Versioning:** producer/consumer dùng cùng schema source; breaking changes cần migration/rollout plan, bao gồm stored event/continuation cũ. Pydantic có thể là source cho OpenAPI của public API đã chọn, không mặc định mọi internal contract phải có REST router.

## 7. State, memory và skill update đi qua ai?

| Intent của Runtime | Authority nhận và lưu | Sau khi thành công |
| --- | --- | --- |
| Reply hoặc compaction summary | Task Services/session owner | Context Builder đọc session version phù hợp ở lượt sau |
| Tiến độ, wait, delegation, outcome | Coordination | Checkpoint/lifecycle và dispatch tiếp theo theo trạng thái đã ghi |
| Memory candidate/update | Memory qua Governance policy | Chỉ entry được chấp nhận mới có thể được retrieval theo scope |
| Skill draft từ trace | Skills + validation/eval + human review | Registry tham chiếu published version được duyệt |
| Tool effect | Integrations qua authorization/approval | Receipt trở lại runtime; không chỉ tin câu trả lời model |

Không để “Check/Record/Route ghi hết” bị hiểu thành direct write tùy ý sang mọi schema. Một node trên diagram vẫn có thể gọi nhiều module contract với owner riêng. Không sửa diagram trong đợt tài liệu này.

## 8. Contract review trước khi team bắt đầu implementation phụ thuộc

Mỗi contract cần producer/consumer owners, Fxx liên quan, schema source/version, trusted identity, read/write scope, state transition, durable acknowledgement, idempotency/concurrency, failure/retry owner, correlation, compatibility và test cases.

Các case nền tảng đề xuất: duplicate cùng/khác payload; stale config/proposal; unauthorized resource reference; hai worker/approver cạnh tranh; crash trước/sau dispatch; permission revoke trong wait/stream; late reply; replay gap; no evidence và external outcome uncertain. Thời hạn, capacity, RPO/RTO và ngưỡng pass chưa chốt: không tự thêm con số vào contract.

## 9. Những gì cần chốt tiếp

Ưu tiên phần còn mở Q01–Q03 trong [Scope](scope.md): mapping task/run, cơ chế enforce authority đã chốt và approval contract. Hero GSM đã chọn: cần contract cho nguồn fixture, hai nhánh SharePoint/KB, human approval và tạo task/notification nhân lực. Thiết kế policy framework trước, chưa mở rộng role matrix/edge case. Model/embedding/vector/DB migration/artifact storage, thông số stream và worker topology ở Q09/Q10; không lấy các default Redis/S3/Guacamole trong attachment làm quyết định triển khai.

`API_DESIGN.md` và `DATABASE_DESIGN.md` được gửi để review, còn xung đột scope/constraint. Xem [bản review có line references](reviews/api-database-review-2026-09-18.md) trước khi dùng chúng viết API/schema. Không tự áp dụng tên endpoint, enum, key hoặc policy “doc-pinned” mà thiếu decision hiện hành.
