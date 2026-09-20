# SPEC 003 — Task, run và harness state

> v0.2 · 19/09/2026 · hướng P01/P03 và chỉnh sửa đã được Project Lead duyệt theo [ADR 004](../decisions/004-week1-contract-alignment.md). BE/AI phải rà physical fields/constraints trước database. Chưa có implementation nghiệp vụ.

## 1. Mapping và conversation queue

| Entity | Quy tắc | Owner ghi |
| --- | --- | --- |
| Conversation/message | History theo quyền; nhiều request theo thời gian | Task Services |
| Turn request | Intake bền, FIFO trong conversation; không đồng nhất với task/run | Task Services + Coordination |
| Task | Work trên board; chat thường/routine alert không tự tạo task | Task Services |
| Run | Execution của một agent, nhiều model/tool rounds; task_id nullable | Coordination |
| Assignment | Parent-child run cùng task điều tra; không tạo task board mới | Coordination |
| Checkpoint | thread_id = run_id, namespace theo org; PostgreSQL | Coordination/LangGraph |
| Proposal/decision | Nội dung/revision được duyệt và human decision | Governance |
| Handoff/effect receipt | Kết quả bền của việc chuyển HR, liên kết proposal/revision | Task Services |

Hero GSM: routine alert có run không task; follow-up điều tra tạo một task. Run Agent 1, coordinator, hai specialist cùng task điều tra. Approve chuyển HR tạo task HR riêng, source_task_id liên kết task điều tra; HR task giữ open và không có execution tiếp trong demo.

Mỗi conversation có một top-level request active. Request mới được nhận và lưu queue FIFO, không trả conflict chỉ vì conversation bận. Child run có thể song song; waiting_human/waiting_children giữ slot. Human reply có wait/run ref và approval decision đi thẳng vào run đang chờ, không xếp sau nó. Không tự đoán mọi tin nhắn mới là reply cho wait.

Terminal succeeded/failed/cancelled giải phóng slot để claim request kế tiếp. Retry terminal là request/run mới có liên kết, không phục hồi ngầm vị trí đã hoàn tất. Hủy queued request được authorize và serialize với claim; chỉ queued mới hủy bằng thao tác queue. Sửa queued request bằng hủy rồi gửi mới. Queue sống qua restart; worker không được claim hai top-level requests cùng conversation. Cơ chế lock/lease vật lý và queue limits thuộc implementation task.

Khi dequeue: kiểm lại quyền, resolve execution scope, pin config version và dựng context tại thời điểm chạy. Intake lưu request_id trước; chưa cần tạo run/config pin ngay lúc xếp hàng. Hướng phân loại chat/work do backend/runtime quyết định; ambiguity → hỏi human. Thời điểm resolve task/run cụ thể của intent thuộc task spec P01.6, không ép FE tự chọn intent.

## 2. Logical records và protected invariants

Mọi record có org_id, opaque ID, UTC timestamp; mutable records có version. Không liên kết record khác org. Đây chưa phải DDL/ORM.

| Record | Dữ liệu cần có |
| --- | --- |
| Message | message_id, conversation_id, sequence, author_ref, request_id?, run_id?, content_ref, source_refs |
| Turn request | request_id, conversation_id, requester_id, enqueue_sequence, input_ref, target_agent_id, status, run_id?, version |
| Task | task_id, requester_id, assignee_ref, objective, conversation_id?, source_task_id?, status, result_ref?, version |
| Run | run_id, request_id?, task_id?, conversation_id?, initiator_id, agent_id, config_version, execution_scope_ref, parent_run_id?, status, wait_reason?, checkpoint_ref?, version |
| Assignment | assignment_id, parent_run_id, child_run_id, target_agent_id, objective, input_refs, allowed_scope_ref, status, delegation_key |
| Proposal | proposal_id, run_id, revision, content_digest, action, recipient_ref, payload_ref, approver_ref, status, expires_at, version |
| Decision | decision_id, proposal_id, revision, actor_id, choice, comment?; append-only |
| Runtime outcome | activation_id, run_id, outcome_kind, payload_digest, receipt_ref |
| Pending effect / handoff | effect_key, handoff_id?, proposal_id?, proposal_revision?, requester/run refs, payload_digest, status, failure_code?, receipt_ref?, version |
| Receipt | effect_key, proposal/revision refs, committed task/notification refs, committed_at |
| Notification | notification_id, recipient_id, sequence, target_ref, source_effect_key, read_at? |
| Outbox | event_id, aggregate identity/version, event_type, schema_version, payload refs, correlation/causation, audience/resource refs, dispatch metadata |

Dedupe: intake unique (org_id, requester_id, operation, Idempotency-Key); routine occurrence unique (org_id,routine_id,scheduled_at); assignment unique (org_id,parent_run_id,delegation_key); runtime outcome unique (org_id,activation_id); effect unique (org_id,effect_key). Notification unique (org_id,source_effect_key,recipient_id). Cùng key khác payload là conflict, không overwrite receipt. Rejected attempt không xóa key của accepted operation trước đó.

Một logical publication/revision và một HR effect/revision; duplicate event/decision/dispatch không tạo thêm task/notification. Source/task refs không tự cấp quyền đọc. Queue order, publication và stream cursor là ba thứ tự khác nhau.

## 3. Run và task lifecycle

| Run state | Nghĩa / tiếp tục |
| --- | --- |
| queued | Run đã được admit, chờ worker; không đồng nghĩa mọi queued request đã có run |
| running | Context → model → check/record/route |
| waiting_children | Assignment và pending dispatch đã lưu; chờ đủ kết quả theo assignment |
| waiting_human | Wait/proposal đã lưu; wait_reason = approval, access hoặc input |
| succeeded | Outcome/effect cần thiết đã được ghi nhận |
| failed / cancelled | Terminal; retry chủ động tạo run mới có liên kết |

Resume wait/crash dùng cùng run/thread. Access-help không có approve vượt deny; sau quyền thực sự đổi, resume kiểm lại quyền và scope trước đọc/effect. Checkpoint giữ execution state, không thay decision/session/effect truth. Retry/timeout/budget/cancel propagation cụ thể còn cần task owner chọn.

Task: open → in_progress → waiting → completed|failed|cancelled; root workflow owner tổng hợp. Child hoàn tất không tự complete task chung. Reject chuyển HR kết thúc điều tra với kết quả “không chuyển việc”; không tạo HR task. Approval reject vẫn phải ghi kết quả và giải phóng wait/queue, không bỏ run treo.

## 4. Delegation và context

Ghi parent outcome/assignment/pending dispatch trước khi chạy child. Child nhận mục tiêu, relevant input/evidence refs, execution scope bằng hoặc hẹp hơn parent và config pin; không copy toàn transcript. Kết quả keyed theo assignment ID, không overwrite hai nhánh.

Coordinator công bố report/request approval một lần theo publication key (run_id,output_revision,output_kind). Agent 1 nhận receipt, không đăng lại report. Revision mới sau human revise chạy tiếp cùng coordinator run; approval cũ không carry-over.

Config pin bảo đảm tái lập, không pin quyền cũ. Execution scope dùng cho cả chat/routine/work; null task không đồng nghĩa scope toàn workspace. Memory/skill auto-update không là prerequisite hero flow.

## 5. Checkpoint, effect và handoff

PostgreSQL checkpointer phục hồi graph; effect cần intent/receipt riêng vì code có thể chạy lại quanh interrupt. [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence), [interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts).

Lưu wait/proposal trước notify, decision trước wakeup, assignment trước child dispatch. Reconciler đối chiếu checkpoint, pending records và receipts sau crash; không đoán effect chưa chạy chỉ vì không nhận response.

Handoff status: pending → waiting_access|succeeded|failed; waiting_access có thể về pending sau quyền thực sự thay đổi và recheck. Failed là kết quả chắc chắn sau đối chiếu receipt; không kết luận failed chỉ vì timeout không rõ commit. Retry explicit của failed effect phải recheck binding/quyền và giữ cùng logical effect identity, tăng version/attempt; không tạo effect thứ hai cho cùng approved handoff.

Dispatch kiểm ba gate: approval binding (revision/digest/recipient/hạn), caller authority (requester ∩ agent ∩ execution scope), recipient access (HR với toàn payload/evidence cần thiết). Fail access → waiting_access + access-help; không tạo một phần HR effect. Chi tiết [005](005-policy-framework.md).

Transaction CreateHRHandoff: HR task + notification record + receipt + handoff succeeded + outbox events. UI chỉ báo thành công từ handoff state/receipt đã commit, không đợi xem notification riêng HR. Event không quyết định business success và không thực thi effect. source_task_id chỉ provenance.

## 6. Outbox và stream ordering

Business mutation và outbox append cùng PostgreSQL transaction. Dispatcher có thể retry publish; event_id giữ nguyên, consumer dedupe. Giữ durable event/delivery history trong retention để SSE replay; đánh dấu dispatched không đồng nghĩa xóa event hoặc mọi viewer đã nhận. Không thêm broker hay event sourcing toàn platform.

Stream cursor do server cấp trên durable delivery order của event đã commit; không dùng max sequence/auto-increment cấp trước commit làm watermark vì transaction có thể commit đảo thứ tự. BE phải chọn và chứng minh cơ chế delivery-order/claim khi review physical schema. Cursor gắn scope stream, không phải quyền đọc; replay luôn re-authorize theo viewer hiện hành. Retention/dedupe window còn ở T08. [SSE contract](004-api-events.md).

## 7. Kiểm chứng và phần mở

Kiểm queue FIFO/restart/claim-vs-cancel, reply/approval vượt queue, terminal giải phóng slot, pin config và recheck quyền; duplicate child result/approval; crash commit-trước-publish; disconnect lúc HR effect hoàn tất; không duplicate report/task/notification. Không dùng scaffold smoke làm evidence.

Driver/migration/claim đã chọn ở [ADR 005](../decisions/005-persistence-and-rag-stack.md). BE/AI rà field/constraints, lease, cursor ordering, canonical serializer và config limits trước implementation. Queue capacity, timeout/retry, expires_at, outbox retention và metric demo chưa có default. Allowed paths và owner theo task, không lấy spec làm quyền sửa toàn repo.
