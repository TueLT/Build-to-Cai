# SPEC 004 — API, event và contract liên module tuần 1

> Draft v0.1 · BE dẫn, FE/AI/DEVOPS review · P02/P03 chưa duyệt. Tên route/field dưới đây là **proposal**, không phải API đã triển khai. Hiện chỉ `/api/health` tồn tại. [Review P02.1/P02.3](../reviews/spec004-p02-review-2026-09-18.md) ngày 18/09 ghi gap G01–G09 và H04–H08 cần xử lý trước khi duyệt.

## 1. Quy ước v1

- Prefix proposal `/api/v1`; ID là opaque string, timestamp RFC3339 UTC; timezone lịch là IANA name trong routine config. `?` trong bảng = nullable, `[]` = array; field không đánh `?` bắt buộc. JSON unknown fields trong command bị reject. Không dùng payload ví dụ làm permission.
- BE sở hữu Pydantic command/response/event models ở backend theo module; xuất OpenAPI/JSON Schema vào `contracts/` bằng công cụ được chọn sau review. FE không sửa tay schema thứ hai. [OpenAPI](https://spec.openapis.org/oas/v3.1.1.html).
- Mọi request protected xác minh identity/audience/org/resource; server tạo `initiator_id`, `org_id`, actor chain. Client/model không được gửi trusted policy decision hoặc tự khai user có quyền.
- Mutation nhận `Idempotency-Key`; key scope theo [003](003-execution-state.md), payload digest conflict → 409. Gửi lại cùng payload trả cùng logical result. Revision dùng `expected_version`/`proposal_revision`, không silently overwrite.
- Error body: `code`, `message`, `correlation_id`, `retryable`; status 401 identity, 403 không đủ quyền (hoặc 404 che existence theo disclosure), 404 absent, 409 conflict, 422 schema, 503 dependency. Model không tự xử lý lỗi bằng nâng quyền.

## 2. HTTP boundary đề xuất

| Operation / route | Input body/query | Response và durable effect |
| --- | --- | --- |
| `POST /conversations/{id}/messages` | `client_message_id`, `text`, `target_agent_id`, `intent: chat|work`, `attachment_refs[]` | 202 `AcceptedTurn`; lưu message/intake/pending run trước ack. Work tạo task, chat không tự tạo task bảng. FE cần review explicit intent P01/P02 |
| `GET /conversations/{id}/messages?after_sequence=…` | Conversation + cursor | 200 `items: Message[]`, `next_sequence`; chỉ messages viewer được phép đọc |
| `GET /tasks/{id}` | Task ID | 200 `TaskView` theo quyền; task HR có `source_task_id` nhưng ref không tự cho quyền đọc task nguồn |
| `GET /runs/{id}` | Run ID | 200 `RunView`: status, wait reason, child summary, output refs được phép; không trả raw checkpoint |
| `GET /approvals/{id}` | Proposal ID | 200 `ApprovalView` và nội dung đủ quyền xem, không lộ toàn bộ transcript |
| `POST /approvals/{id}/decisions` | `proposal_revision`, `expected_version`, `choice: approve|reject|revise`, `comment?` | 202 `DecisionReceipt`; lưu decision + wakeup intent. `revise` cần comment; chưa khẳng định action đã chạy |
| `GET /notifications?after_sequence=…` | Cursor riêng recipient | 200 `items: NotificationView[]`, `next_sequence`; backend tự chọn recipient từ identity |

Task/routine creation và registry configuration APIs toàn platform nằm ngoài bộ route tuần 1 này; demo setup dùng cấu hình/seed task riêng được duyệt, không tạo inline credentials hoặc bypass policy. Không mở public endpoint tuỳ ý run routine bằng cách giả creator.

## 3. Payload tối thiểu

| Type | Field |
| --- | --- |
| `AcceptedTurn` | `message_id`, `conversation_id`, `task_id?`, `run_id`, `status: queued`, `correlation_id` |
| `Message` | `message_id`, `conversation_id`, `sequence`, `author_ref`, `text`, `run_id?`, `source_refs[]`, `created_at` |
| `TaskView` | `task_id`, `objective`, `status`, `requester_ref`, `assignee_ref`, `conversation_id?`, `source_task_id?`, `result_ref?`, `version` |
| `RunView` | `run_id`, `task_id?`, `status`, `wait_reason?`, `agent_ref`, `child_refs[]`, `output_refs[]`, `version` |
| `ApprovalView` | `proposal_id`, `run_id`, `revision`, `version`, `status`, `action`, `target_ref`, `payload_summary`, `source_refs[]`, `approver_ref` |
| `DecisionReceipt` | `decision_id`, `proposal_id`, `proposal_revision`, `choice`, `recorded_at`, `resume_status: pending|not_required` |
| `NotificationView` | `notification_id`, `sequence`, `kind: alert|approval|task_assigned`, `target_ref`, `summary`, `created_at`, `read_at?` |

Reference shape: `{type, id}`; agent ref thêm config version khi phục vụ execution, source ref theo [006](006-demo-data.md). Sample human decision (ID hoàn toàn minh họa):

```json
{"proposal_revision": 1, "expected_version": 1, "choice": "approve", "comment": null}
```

Decision actor lấy từ session/token đã verify; không có `actor_id` hay `is_admin` trong client body. Approve chỉ ghi quyết định; FE theo dõi task/notification receipt tiếp theo để hiển thị “đã chuyển”.

## 4. Contract nội bộ — cùng process hay message đều cùng nghĩa

Mọi command nội bộ có `contract_version`, `command_id`, `correlation_id`, server-attested `execution_context_ref`, `idempotency_key`. Scope và credentials không nằm trong text model.

| Command | Producer → consumer | Payload → result |
| --- | --- | --- |
| `SubmitOccurrence` | Routine scheduler → Task Services/Coordination | `routine_id, scheduled_at, fixture_set_id` → accepted run; lookup creator/agent/config phía server |
| `StartRun` | Coordination → Runtime | `run_id, agent_id, config_version, objective, input_refs, checkpoint_ref?` → accepted activation |
| `Delegate` | Runtime → Coordination | `parent_run_id, delegation_key, target_agent_id, objective, input_refs` → assignment/child IDs sau authorize + ghi intent |
| `ReadMetrics` | Runtime → Integrations/data processing | `source_ref, metric_id, window, region_ids[]` → `MetricsResult` theo 006 |
| `RetrieveEvidence` | Runtime → Knowledge | `query, corpus_ref, filters` → `KnowledgeResult` theo 006; scope không nhận từ model |
| `ReportOutcome` | Runtime → Coordination/owner | `run_id, activation_id, expected_version, outcome_kind, payload_ref, source_refs` → persisted receipt |
| `RequestApproval` | Runtime → Governance | `run_id, action, target_ref, payload_ref, content_digest, source_refs` → proposal/revision; approver do routing resolve |
| `CreateHRHandoff` | Approved effect dispatcher → Task Services | `effect_key, proposal_id, proposal_revision, source_task_id, assignee_user_id, approved_payload_ref` → HR task/notification IDs |

`outcome_kind` proposal: `tool_request|delegate|human_request|final|failure`. Envelope không tự cấp quyền; consumer lookup/verify execution context, target và current policy. `CreateHRHandoff` chỉ chấp nhận payload/recipient khớp approval, ghi transaction/receipt theo 003.

## 5. Event và UI updates

Event envelope v1: `event_id`, `schema_version`, `org_id`, `aggregate_type`, `aggregate_id`, `sequence`, `event_type`, `occurred_at`, `correlation_id`, `causation_id`, `payload`. `org_id` chỉ internal; API filter theo viewer. Sequence chỉ có nghĩa trong cùng aggregate, không phải global order.

| Event | Producer | Payload tối thiểu |
| --- | --- | --- |
| `run.status_changed` | Coordination | `run_id, status, wait_reason?, version` |
| `assignment.completed` | Coordination | `assignment_id, child_run_id, outcome_ref` |
| `approval.requested/decided` | Governance | `proposal_id, revision, decision_id?` |
| `message.created` | Task Services | `conversation_id, message_id, sequence` |
| `task.created` | Task Services | `task_id, source_task_id?` |
| `notification.created` | Task Services | `notification_id, recipient_id, target_ref` |

Event ghi/publish sau durable mutation, at-least-once; consumer dedupe `event_id`, không chạy effect lại vì UI nhận event lặp. Worker mất event phải đọc/reconcile pending work; không cần chọn broker chỉ để có event contract.

P02 đề xuất FE polling resource/notification snapshot trước; không trộn cursor per-run thành cursor conversation. Poll interval/cursor lifetime chưa chốt; invalid cursor → lỗi rõ và đọc snapshot lại. Nếu chọn SSE sau review, dùng cùng payload và quyền, thêm replay contract riêng. Không coi client connect lại là yêu cầu rerun task.

## 6. Bàn giao và kiểm chứng

Review cùng FE/AI/DEVOPS trước implementation. Sinh client/schema từ nguồn backend, validate ví dụ và contract tests sau khi schema được duyệt. Kiểm duplicate key cùng/khác payload, wrong actor, wrong revision, org/resource mismatch, refresh đọc đúng state và decision 202 không bị hiển thị thành effect success. Không thay code hoặc bổ sung route khi chỉ cập nhật tài liệu này.

## 7. Vấn đề mở từ review P02.1 và P02.3

[Review ngày 18/09/2026](../reviews/spec004-p02-review-2026-09-18.md) giữ hướng chung nhưng ghi nhận các gap cần xử lý trong spec này trước khi P02.1 được duyệt. G01–G05 phải xử lý; G06–G09 là chỉnh nhỏ gộp cùng vòng sửa. Bổ sung cùng ngày sau thảo luận P02.3: H04–H08 (H04/H08 đào sâu G04/G05 dưới góc độ idempotency và concurrency) phải được xử lý — trừ H05 là chỉnh nhỏ gộp chung — trước khi P02.3 được duyệt.

| Mã | Vấn đề | Cần chốt |
| --- | --- | --- |
| G01 | Error `code` chưa có giá trị; 409 che nhiều nguyên nhân (idempotency, version/revision, active turn) | Danh sách `code` v1 trong §1 |
| G02 | Thiếu route/quy tắc discovery: conversation demo, approval pending, task list | Thêm route tối thiểu hoặc ghi rõ seed/notification là kênh duy nhất tuần 1 |
| G03 | `NotificationView.read_at?` không có mutation nào set | Bỏ field khỏi v1 hoặc thêm route mark-read |
| G04 | `client_message_id` trùng vai trò với `Idempotency-Key` trên cùng route | Chọn một cơ chế dedupe |
| G05 | Enum status trong view theo 003 chưa duyệt; `expected_version` vs `proposal_revision` chưa pin semantics | Khóa cùng P03.3/P03.9; một câu định nghĩa hai token |
| G06 | `resume_status: not_required` chưa định nghĩa | Semantics khớp P03.9 |
| G07 | `attachment_refs[]` request vs `source_refs[]` response | Thống nhất theo `SourceRef` của [006](006-demo-data.md) |
| G08 | Cursor: chưa ghi hành vi thiếu `after_sequence` và page size default | Bổ sung quy ước §1 |
| G09 | `AcceptedTurn.status` là enum một giá trị | Bỏ field hoặc ghi extensibility |
| H04 | Hai cơ chế dedupe song song trên POST messages (G04 dưới góc độ P02.3) | Chọn một cơ chế; một phương án bỏ `client_message_id`, dùng header cho mọi mutation (chưa duyệt) |
| H05 | “Cùng payload” chưa định nghĩa digest trên canonical form | Một câu quy ước digest trong §1 |
| H06 | Chưa có quy tắc idempotency key được giữ từ khi nào | Chỉ giữ key sau durable-accepted 202; reject không đốt key; retention reference T08 |
| H07 | 409 che nhiều nguyên nhân idempotency/version/revision — nguyên tắc thuộc P02.3 | Mọi 409 kèm `code` phân biệt; giá trị chốt cùng G01 |
| H08 | `expected_version`/`proposal_revision` chưa pin semantics và map route/command (G05) | Định nghĩa hai token; map tuần 1; tách bạch HTTP key với `effect_key` |

Không giá trị nào trong bảng được coi là đã chọn; không implement phần phụ thuộc trước khi có approval theo [todo](../../todo.md).
