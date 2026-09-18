# SPEC 004 — API, event và contract liên module tuần 1

> Draft v0.1 · BE dẫn, FE/AI/DEVOPS review · P02/P03 chưa duyệt. Tên route/field dưới đây là **proposal**, không phải API đã triển khai. Hiện chỉ `/api/health` tồn tại.

## 1. Quy ước v1

- Prefix proposal `/api/v1`; ID là opaque string, timestamp RFC3339 UTC; timezone lịch là IANA name trong routine config. `?` trong bảng = nullable, `[]` = array; field không đánh `?` bắt buộc. JSON unknown fields trong command bị reject. Không dùng payload ví dụ làm permission.
- BE sở hữu Pydantic command/response/event models ở backend theo module; xuất OpenAPI/JSON Schema vào `contracts/` bằng script FastAPI native — `app.openapi()` cho routes, schema event/envelope gài qua `app.webhooks` để nằm chung `openapi.json` (fallback `model_json_schema()` nếu webhooks không phủ đủ); FE sinh types bằng `openapi-typescript` types-only, client runtime để mở; artifact sinh ra commit vào `contracts/` (điều chỉnh 18/09, chưa duyệt). FE không sửa tay schema thứ hai. [OpenAPI](https://spec.openapis.org/oas/v3.1.1.html).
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
| `GET /stream` | SSE một kết nối theo viewer; auth cùng cơ chế REST (fetch-based SSE) hoặc one-time stream ticket nếu dùng EventSource gốc — chốt một trong hai trước khi triển khai; không nhận token trong query param; resume theo sequence per-aggregate | Stream envelope mục 5, server lọc quyền trước khi đẩy; GET snapshot giữ vai trò bootstrap/fallback, không polling nền |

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

Decision actor lấy từ session/token đã verify; không có `actor_id` hay `is_admin` trong client body. Approve chỉ ghi quyết định; FE theo dõi task/notification receipt tiếp theo để hiển thị “đã chuyển”. Receipt 202 (`AcceptedTurn`, `DecisionReceipt`) không mang trạng thái hoàn thành — “đã nhận” với “đã hoàn thành effect” phân biệt bằng event/record xuất hiện sau: decision đợi `task.created` + `notification.created` khớp correlation, POST messages hoàn thành khi reply/report của agent đến qua `message.created`; sau reconnect, FE đối chiếu từ snapshot GET, không chờ replay (hành vi tuần 1, chưa duyệt).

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

Event envelope v1 (record nội bộ): `event_id`, `schema_version`, `org_id`, `aggregate_type`, `aggregate_id`, `sequence`, `event_type`, `occurred_at`, `correlation_id`, `causation_id`, `payload`. Trên wire SSE, `data:` serialize envelope **không `org_id`** — org ngầm theo viewer đã xác thực; frame không dùng SSE `id:`/`Last-Event-ID`, FE tự track sequence per-aggregate từ envelope (điều chỉnh 18/09, chưa duyệt). Sequence chỉ có nghĩa trong cùng aggregate, không phải global order; tuần 1 sequence chỉ dùng để phát hiện gap → resnapshot, không dùng replay. `event_id` là UUID unique toàn cục, không tái sử dụng; `schema_version` là version payload của từng event type; FE ignore unknown `event_type`.

| Event | Producer | Payload tối thiểu |
| --- | --- | --- |
| `run.status_changed` | Coordination | `run_id, status, wait_reason?, version` |
| `assignment.completed` | Coordination | `assignment_id, child_run_id, outcome_ref` |
| `approval.requested` | Governance | `proposal_id, revision`; phát lại cho mỗi revision mới khi revise |
| `approval.decided` | Governance | `proposal_id, revision, decision_id, choice: approve|reject|revise` |
| `message.created` | Task Services | `conversation_id, message_id, sequence` |
| `task.created` | Task Services | `task_id, source_task_id?` |
| `notification.created` | Task Services | `notification_id, recipient_id, target_ref` |

Event ghi/publish sau durable mutation, at-least-once; consumer dedupe `event_id`, không chạy effect lại vì UI nhận event lặp. Worker mất event phải đọc/reconcile pending work; không cần chọn broker chỉ để có event contract. Payload event là refs + đủ để route; nội dung UI luôn fetch lại qua GET đã lọc quyền — event không phải enforcement surface mới (điều chỉnh 18/09, chưa duyệt).

Tuần 1 không có event store/replay: stream bắn từ thời điểm subscribe, reconnect luôn đọc lại snapshot rồi subscribe lại; sequence per-aggregate do producer cấp khi publish, chỉ dùng phát hiện gap. Nếu cần replay/audit, bổ sung bảng outbox (thuộc persistence) và sửa contract này cùng retention ở T08 — không làm ngầm. Aggregate mapping tuần 1: `run.status_changed` → `run/{run_id}`; `assignment.completed` → `run/{parent_run_id}`; `approval.requested/decided` → `proposal/{proposal_id}`; `message.created` → `conversation/{conversation_id}` (sequence conversation); `task.created` → `task/{task_id}`; `notification.created` → `recipient/{recipient_id}` (sequence notification theo recipient trong [003](003-execution-state.md)). `correlation_id` chung một top-level turn như `AcceptedTurn`; `causation_id` là event/command ngay trước; `task.created` và `notification.created` mang `correlation_id` của turn gốc để FE liên kết decision với HR effect. Tuần 1 không có event riêng cho task status và handoff outcome: sau decision, UI hiển thị "đang áp dụng" đến khi `task.created` + `notification.created` khớp correlation xuất hiện; failure tuần 1 kiểm bằng record, không bằng event. Nếu effect không tạo được, UI giữ "đang áp dụng" cho đến khi đọc lại snapshot — không có event failure tuần 1; đây là hành vi đã chấp nhận của tuần 1, khi cần failure event/replay thì sửa cùng cơ chế outbox đã nêu ở trên, không làm ngầm.

P02 (điều chỉnh 18/09, chưa duyệt): tuần 1 dùng SSE làm kênh cập nhật UI thay polling định kỳ; WebSocket và broker vẫn ngoài scope. Contract:

- FE mở một kết nối `GET /stream` duy nhất; server lọc theo quyền viewer trước khi đẩy, cùng payload và quyền với REST; không per-resource connection. Envelope ở trên (không `org_id` trên wire) là payload trực tiếp của stream, nên P02.6 chốt cùng vòng hoặc trước P02.5.
- Auth stream: mặc định fetch-based SSE dùng cùng Authorization header với REST; nếu dùng EventSource gốc thì thêm one-time stream ticket TTL ngắn; không nhận token trong query param. Chốt một trong hai trước khi triển khai.
- Bootstrap đọc snapshot GET hiện tại lấy cursor rồi subscribe; gap sequence trong cùng aggregate → đọc lại snapshot. Không trộn cursor per-run thành cursor conversation; invalid cursor → lỗi rõ và đọc snapshot lại.
- Delivery at-least-once; FE dedupe `event_id` và track sequence per-aggregate để phát hiện gap; reconnect không replay — luôn resnapshot rồi subscribe lại; client connect lại không phải yêu cầu rerun task và duplicate event không chạy effect nào.
- Heartbeat, reconnect backoff, chống proxy buffering là cấu hình (T08). Stream fail → đọc lại snapshot/refresh, không polling nền định kỳ. Payload stream serialize từ cùng Pydantic models (mục 1), không schema thứ hai.

## 6. Bàn giao và kiểm chứng

Review cùng FE/AI/DEVOPS trước implementation. Sinh client/schema từ nguồn backend, validate ví dụ và contract tests sau khi schema được duyệt. Kiểm duplicate key cùng/khác payload, wrong actor, wrong revision, org/resource mismatch, refresh đọc đúng state, decision 202 không bị hiển thị thành effect success và UI giữ trạng thái chờ cho đến khi event/record xác nhận xuất hiện. Riêng SSE: kiểm bootstrap snapshot→stream, reconnect sau khi mất event (gap → resnapshot), stream từ chối token hết hạn, không nhận event ngoài quyền viewer và fallback đọc lại snapshot khi stream fail; E2E assert trên UI state cuối, không assert frame stream. Không thay code hoặc bổ sung route khi chỉ cập nhật tài liệu này.
