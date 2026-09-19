# SPEC 004 — API, event và contract liên module tuần 1

> v0.2 · 19/09/2026 · hướng P02 được Project Lead duyệt, điều chỉnh theo [ADR 004](../decisions/004-week1-contract-alignment.md). Contract logic dưới đây để BE/FE/AI cụ thể hóa schema và tests; chưa có business API implementation. Không dùng review 18/09 làm contract thay bản này.

## 1. Quy ước và schema source

- Prefix /api/v1; opaque IDs, timestamp RFC3339 UTC. Verify identity/org/audience/resource ở server; client không tự khai initiator, quyền hay policy decision. Command unknown fields bị reject.
- Backend Pydantic là schema source. FastAPI app.openapi() xuất contracts/openapi.json cho REST; Pydantic model_json_schema() xuất SSE event schemas riêng dưới contracts/events/. Không đăng ký SSE bằng app.webhooks. FE dùng openapi-typescript types-only cho REST; công cụ generate event types do BE/FE chọn/pin trước implementation. Artifact generated được commit, không sửa tay hay có schema viết lại thứ hai.
- Mutations dùng Idempotency-Key. Bỏ client_message_id khỏi POST messages. Cùng accepted key/payload trả logical receipt cũ; khác payload trả 409. Request chưa accepted bị reject không tạo key mới; không xóa accepted key khi gặp request conflict. Auth hiện hành vẫn kiểm khi replay, không lộ receipt sau mất quyền.
- Mutable updates có expected_version; proposal_revision là version nội dung riêng. Canonical digest do backend tính, bao gồm recipient và nội dung effect. Cần pin serializer (nested maps/defaults/numeric/text normalization) và contract tests; field order ngoài cùng một mình chưa đủ định nghĩa canonical form.
- Error: code, message an toàn, correlation_id, retryable. 401 identity; 403 denied/404 che existence; 409 idempotency/version/revision conflict; 422 schema; dependency lỗi không lộ internals. Giá trị error-code enum cuối, pagination default/max, quota và cursor lifetime cần BE/FE chốt khi sinh schema; không gán con số ngầm.

## 2. HTTP contract tối thiểu

Tên routes/fields dưới đây là bản cập nhật contract logic; chốt schema version khi giao implementation. Protected GET luôn filter theo viewer; pagination giới hạn, không đọc toàn history mặc định.

| Route | Input / kết quả |
| --- | --- |
| GET /conversations | Danh sách theo quyền + pagination, cung cấp conversation ID cho UI |
| POST /conversations | Target agent/context được phép → ConversationView; không hardcode seed ID |
| POST /conversations/{id}/messages | text, target_agent_id, attachment_refs[]; không bắt intent: chat/work → 202 AcceptedRequest sau durable intake |
| GET /conversations/{id}/messages | after_sequence/page controls → Message[] + next cursor/version |
| GET /conversations/{id}/requests | Queue/current requests theo quyền, trạng thái và run ref khi có |
| POST /requests/{id}/cancel | expected_version; chỉ hủy queued request, serialize với claim; active run cancel là contract khác |
| POST /runs/{id}/replies | wait_id, wait_revision, text, attachment_refs[] → receipt; chỉ input wait tương ứng, không bỏ qua approval endpoint |
| GET /tasks; GET /tasks/{id} | List/detail theo quyền, không mở quyền source_task_id ngầm |
| GET /runs/{id} | Lifecycle/child summaries/output refs theo quyền; không raw checkpoint |
| GET /approvals/{id} | Canonical payload đầy đủ + recipient/revision/digest/expiry + effect ref theo quyền |
| POST /approvals/{id}/decisions | proposal_revision, expected_version, choice approve/reject/revise, comment?; revise cần feedback → 202 DecisionReceipt |
| GET /approvals/{id}/handoff?revision=… | HandoffView cho proposal/revision; đọc bằng quyền effect/requester, không yêu cầu quyền notification HR |
| GET /notifications | Recipient tự resolve từ identity; items + cursor |
| POST /notifications/{id}/read | Mark-read idempotent theo recipient; giữ read_at lần đầu |
| GET /stream | Một fetch-based SSE theo viewer; Authorization header, stream cursor khi reconnect |

Routine/agent configuration APIs thuộc tuần 1, xem [007](007-week1-configuration.md); seed không thay UI/API. Notification là một entry point cho approval, không thay conversation/task discovery. Full CRUD toàn platform không được suy ra từ bảng này.

Queue request mới khác human reply/approval phục vụ run hiện tại. Backend/runtime phân loại command hoặc prompt; không rõ thì tạo input wait. Command grammar và rule work/task cuối vẫn mở P01.6; tool call không tự tạo board task. AcceptedRequest có request_id, message_id, conversation_id, task_id?, run_id?, status queued, correlation_id; queued request chưa cần có run. FE đọc lại request state khi dispatch, không tự khởi chạy request mới vì chưa có run_id.

## 3. Views và effect status

| View | Nội dung logic |
| --- | --- |
| Message | message_id, conversation_id, sequence, author_ref, request_id?, run_id?, text/content_ref, source_refs, created_at |
| TaskView | task_id, objective, status, requester_ref, assignee_ref, conversation_id?, source_task_id?, result_ref?, version |
| RunView | run_id, status, wait_reason?, agent_ref, child_refs, output_refs, version |
| ApprovalView | proposal_id, run_id, revision, version, status, action, recipient_ref, canonical_payload, content_digest, expires_at, source_refs, approver_ref, effect_ref? |
| DecisionReceipt | decision_id, proposal_id, proposal_revision, choice, processing_status; accepted không phải effect succeeded |
| HandoffView | handoff_id, proposal_id, proposal_revision, status pending/waiting_access/succeeded/failed, version, safe reason?, task_ref?, receipt_ref? |
| NotificationView | notification_id, sequence, kind, target_ref, summary, read_at? |

Canonical payload approval là nội dung effect thực sự sẽ dùng, không toàn transcript. payload_summary chỉ feed. GET payload cũng kiểm quyền nội dung hiện hành; actor = approver chưa đủ để đọc source bất kỳ. AttachmentRef là input file ref; SourceRef là nguồn làm evidence theo 006; không coi mọi attachment là cited evidence.

Proposal approved khác handoff succeeded. Handoff success nghĩa HR task + notification record + receipt đã commit; không khẳng định HR đã mở task hay mọi external channel đã delivery. Endpoint handoff trả trạng thái an toàn cho requester/authorized reviewer; nội dung task ref vẫn lọc theo quyền. Không chờ task.created và notification.created của HR để xác nhận thành công. Correlation chỉ truy vết; proposal/revision/handoff ID mới liên kết chính xác effect.

Không coi message.created bất kỳ là run completed; message có thể là progress hoặc input request. FE lấy terminal run/request state hoặc handoff status phù hợp. Failure có durable status và status_changed event; UI không treo “đang áp dụng” vô hạn vì contract cố tình bỏ failure.

## 4. Command liên module

Command durable giữ command_id/version, org/correlation, initiator/run/assignment/scope refs và idempotency key. In-process context_ref không serialize sang worker; receiver verify provenance rồi resolver dựng ExecutionContext từ records hiện hành. Không đưa token/credential vào message/prompt.

| Command | Producer → consumer / dữ liệu chính |
| --- | --- |
| SubmitOccurrence | Scheduler → Coordination; routine_id, scheduled_at, fixture_set_id; resolve creator và config lúc chạy |
| StartRun | Coordination → Runtime; run/agent/config/scope refs, objective, input_refs, checkpoint_ref? |
| Delegate | Runtime → Coordination; parent_run_id, delegation_key, target_agent_id, objective, input_refs, allowed scope refs |
| ReadMetrics | Runtime → Integrations; source_ref, metric/window/regions → MetricsResult |
| RetrieveEvidence | Runtime → Knowledge; query, corpus/filter refs → KnowledgeResult; quyền không do model khai |
| ReportOutcome | Runtime → Coordination; run_id, activation_id, expected_version, outcome_kind, payload/source refs → receipt |
| RequestApproval | Runtime → Governance; action, recipient, immutable payload ref/digest, run/source refs; approver resolve server |
| CreateHRHandoff | Dispatcher → Task Services; effect_key, proposal/revision, source_task_id, approved_payload_ref; caller/HR checks riêng → durable receipt |

outcome_kind: tool_request/delegate/human_request/final/failure. Các enum và field implementation phải đi cùng schema version/test, không tạo biến thể riêng từng nhóm.

## 5. Events, outbox và SSE

Internal envelope: event_id, schema_version, org_id, aggregate_type/id, aggregate_version hoặc sequence, event_type, occurred_at, correlation_id, causation_id, payload refs. Wire bỏ org_id, lọc quyền current viewer cho cả live/replay; event metadata cũng cần quyền, không chỉ GET nội dung. Không stream raw checkpoint/source/policy data.

| Event | Identity / FE xử lý |
| --- | --- |
| request.status_changed | request_id/version; queue/run link |
| run.status_changed | run_id/version; status/wait reason |
| assignment.completed | assignment_id/child_run_id; parent summary đọc lại |
| approval.requested/decided | proposal_id/revision; đọc lại ApprovalView |
| handoff.status_changed | handoff_id/proposal_id/revision/version; đọc lại HandoffView, bao gồm failure/access wait |
| message.created | conversation_id/message_id/sequence |
| task.created; task.status_changed | task_id/version; task view theo quyền |
| notification.created | recipient-scoped notification_id/sequence |

Mutation + outbox cùng transaction. Outbox/dispatcher giữ event bền, retry phát ít nhất một lần trong retained delivery path; browser có thể nhận trùng, không hứa exactly-once. Replay dựa durable delivery cursor đã commit (Spec 003), không timestamp hoặc max auto-increment của transaction còn mở. Retention/heartbeat/backoff/slow-client limits ở T08. Không có Kafka/Redis/broker hoặc frontend background polling.

Bootstrap: subscribe → server xác nhận ready ở cursor hợp lệ → FE buffer → GET snapshots → reconcile version/sequence → áp dụng event mới. Mỗi delta/ref dẫn FE fetch lại view; response cũ không overwrite version mới. Dùng cursor riêng stream (opaque, ràng buộc viewer/org), khác aggregate version. FE không suy loss từ gap của event đã bị permission filter.

Reconnect: gửi cursor cuối đã xử lý bằng header của fetch-based SSE; server replay retained events rồi chuyển live qua boundary không hở. Unknown/expired cursor → reset_required và bootstrap lại. Phải validate cursor, không coi cursor là grant. Session hết hạn hoặc quyền đổi phải enforce; khi không thể reconcile permission/view membership, reset stream và purge/resnapshot view. Control frame không mang dữ liệu resource bị deny.

FE dedupe event_id, ignore unknown event_type an toàn, không mutation/rerun từ replay. Snapshot là state truth. Duplicate/delayed/out-of-order notification không tạo business effect. CI schema drift gate chưa tự bổ sung; khi sửa models phải kiểm generated artifacts khớp.

## 6. Verification và phần cần owner chốt

Contract tests: accepted replay, same key/different payload, no accepted-key deletion on 409, stale revision, canonical payload/recipient binding, human reply bypass queue đúng wait. Handoff status requester đọc được nhưng notification HR vẫn bị chặn.

Stream tests: commit trước publish rồi crash; subscription-snapshot race; out-of-order commits không skip cursor; disconnect ở completion; cursor hết hạn; permission revoke; duplicate frame; late snapshot không rollback UI. E2E assert state/effect thật, không dùng frame arrival làm success.

BE/FE khóa error enums, pagination, canonical serializer, queue/reply/config fields và event typegen trong implementation task. Mọi version/TTL/budget/model chưa chọn vẫn ở todo. Không dùng PR docs làm bằng chứng API đã chạy.
