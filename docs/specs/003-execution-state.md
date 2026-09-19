# SPEC 003 — Task, run và harness state

> Draft v0.1 · AI + BE review · P01/P03 chưa được duyệt. Đây là một mapping cụ thể được đề xuất để các nhóm review chung, không phải schema đang chạy.

## 1. Mapping đề xuất

| Entity | Quy tắc v1 | Owner ghi |
| --- | --- | --- |
| Conversation/message | Lưu history; một conversation có nhiều execution theo thời gian | Task Services |
| Task | Công việc trên bảng; `conversation_id` có thể rỗng đối với HR task | Task Services |
| Run | Một execution của một agent, chứa nhiều model/tool rounds; `task_id` nullable | Coordination |
| Assignment | Liên kết parent run với child run/target agent; không tự tạo task trên bảng | Coordination |
| Checkpoint | State của một run; đề xuất `thread_id = run_id`, tách namespace theo org | Coordination qua LangGraph persistence |
| Proposal/decision | Nội dung được duyệt, revision và human decision | Governance |
| Notification | Record dành cho recipient, trỏ message/task/approval; transport là cách báo record | Task Services |

Routine alert tạo run không có task hiển thị. Follow-up điều tra tạo **một task điều tra**, run Agent 1 và các child run coordinator/SharePoint/KB cùng thuộc task đó. Sau approval, **một task HR mới** được tạo và liên kết `source_task_id` tới task điều tra; HR task không có run tự chạy. Chat thường có run với `task_id = null`. Đây là P01; không dùng lại constraint `run.task_id NOT NULL` từ attachment nếu chưa review mapping.

Một top-level turn/conversation đang active: request khác nhận conflict trong proposal v1; child run và human decision không bị chặn bởi giới hạn này. Chưa đề xuất hàng đợi/concurrent turn phức tạp. Giới hạn này cần Project Lead/FE duyệt, không phải hành vi đã xác nhận.

## 2. Dữ liệu tối thiểu và invariants

Mọi record có `org_id`, ID opaque, timestamp UTC và version khi cập nhật. Liên kết khác org bị từ chối. Các field dưới đây là logical schema, chưa chọn SQL types/ORM.

| Record | Field và khóa cần có |
| --- | --- |
| Conversation/message | `conversation_id`, `message_id`, `sequence`, `author_ref`, `run_id?`, `content_ref`, `source_refs[]`; unique sequence trong conversation |
| Task | `task_id`, `requester_id`, `assignee_ref`, `objective`, `conversation_id?`, `source_task_id?`, `status`, `result_ref?`, `version` |
| Run | `run_id`, `task_id?`, `conversation_id?`, `initiator_id`, `agent_id`, `config_version`, `parent_run_id?`, `status`, `wait_reason?`, `checkpoint_ref?`, `version` |
| Assignment | `assignment_id`, `parent_run_id`, `child_run_id`, `target_agent_id`, `objective`, `input_refs[]`, `status`; unique `(org_id,parent_run_id,delegation_key)` |
| Proposal | `proposal_id`, `run_id`, `revision`, `content_digest`, `action`, `target_ref`, `payload_ref`, `approver_ref`, `status` |
| Decision | `decision_id`, `proposal_id`, `revision`, `actor_id`, `choice`, `comment?`; một quyết định hiệu lực/revision |
| Runtime outcome | `activation_id`, `run_id`, `outcome_kind`, `payload_digest`, `receipt_ref`; unique `(org_id,activation_id)`, cùng ID khác payload là conflict |
| Pending effect | `effect_key`, `kind`, `payload_digest`, `status`, `receipt_ref?`; unique `(org_id,effect_key)` |
| Notification | `notification_id`, `recipient_id`, `sequence`, `target_ref`, `source_effect_key`, `read_at?`; unique `(org_id,source_effect_key,recipient_id)` và `(org_id,recipient_id,sequence)` |

Scope dedupe intake: `(org_id, requester_id, operation, idempotency_key)` + hash payload; routine dùng `(org_id,routine_id,scheduled_at)`. Root intake không dùng nullable parent làm unique key. Index cho lookup conversation/sequence, run/status, assignment/parent và notification/recipient cần migration task cụ thể.

## 3. Harness state đề xuất

Một activation là một lần start/resume Runtime, kết thúc khi trả structured outcome cho Coordination; một run có nhiều activation/model/tool rounds. Coordination cấp activation ID; report lặp trả receipt cũ, không tạo outcome khác. Không dùng activation làm task ID.

`RunState` giữ: IDs/correlation; agent/config pin; objective và context refs; current model/tool messages; child assignment IDs/kết quả theo ID; pending proposal/effect refs; budget usage; lifecycle version. Không lưu credential, không coi role từ model là trusted context. Checkpoint không thay Task Services session hoặc Governance decision truth.

| Trạng thái run | Trigger | Bước tiếp theo |
| --- | --- | --- |
| `queued` | Admission và durable dispatch đã ghi | Claim một worker → `running` |
| `running` | Context → model → check/record/route | Tool loop, tạo child, tạo wait hoặc kết thúc |
| `waiting_children` | Assignment + child dispatch đã ghi | Đủ child outcomes → tiếp tục tổng hợp; child fail không tự coi là thành công |
| `waiting_human` | Proposal/wait bền đã ghi | Human approve/revise/reject đúng revision; kiểm lại quyền |
| `succeeded` | Outcome và effect cần thiết đã được ghi nhận | Terminal; duplicate không chạy lại |
| `failed` / `cancelled` | Lỗi không tiếp tục hoặc hủy được xác nhận | Terminal; retry chủ động tạo run mới có liên kết run cũ |

`wait_reason` phân biệt `approval`, `access`, `input`. Thiếu access thì chờ xử lý quyền; không cho nút approve vượt deny. Sau khi quyền được cập nhật ngoài flow, resume kiểm lại access. Resume wait/crash phục hồi **cùng run/thread**; retry terminal tạo run mới. Cơ chế retry/budget cụ thể cần cấu hình đã review.

Task status proposal: `open → in_progress → waiting → completed|failed|cancelled`. Chỉ root workflow owner tổng hợp trạng thái; child complete không được tự complete task. Từ chối chuyển HR kết thúc task điều tra với kết quả “không chuyển việc”, không tạo HR task. HR task mới luôn `open` tại điểm dừng demo.

## 4. Delegation, context và publication

Agent 1 → coordinator → hai specialist. **Ghi parent outcome/assignment/pending dispatch trước khi chạy child.** Parent chuyển `waiting_children`; child nhận mục tiêu, relevant input/evidence refs, giới hạn authority và pinned config, không sao chép toàn bộ transcript. Thu kết quả theo assignment ID để không ghi đè khi hai child cùng hoàn tất.

Coordinator nhận hai kết quả, công bố report/request approval vào conversation được phép. Dùng publication key `(run_id, output_revision, output_kind)` để một report chỉ ghi một lần. Coordinator trả receipt về Agent 1; parent chỉ ghi trạng thái hoàn tất, không đăng lại report. Nếu cần sửa, coordinator tiếp tục trên cùng run và tạo proposal revision mới.

## 5. Checkpoint và effect bền

Checkpoint PostgreSQL hỗ trợ resume vị trí graph. LangGraph resume có thể chạy lại code trước interrupt; effect phải có dedupe/receipt riêng. Không coi checkpoint là transaction với API bên ngoài. [Persistence](https://docs.langchain.com/oss/python/langgraph/persistence), [Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts).

Proposal P03 dùng durable pending-effect record và dispatcher trong backend (chưa chọn worker deployment/library). Ghi proposal + wait intent trước khi notify; decision được lưu trước wakeup. Nếu crash giữa checkpoint và application record, reconciler đọc pending record/receipt để hoàn tất hoặc resume, không làm lại effect theo phỏng đoán.

`CreateHRHandoff` là một operation Task Services: kiểm decision/quyền/target revision → transaction tạo HR task + notification record + receipt theo effect key. Notification transport có thể gửi lại nhưng không tạo record logic thứ hai. Chỉ báo chuyển việc thành công sau commit; UI đọc lại record sau refresh. Không cần atomic transaction xuyên PostgreSQL và SharePoint vì flow này chỉ đọc SharePoint.

Worker claim dùng lifecycle revision/lease hoặc cơ chế tương đương phải được chọn trong implementation task; hai worker không được đồng thời commit cùng outcome. Savepoint cụ thể: accepted intake, child dispatch intent, tool receipt, human wait/decision, final publication/handoff receipt. Không hứa exactly-once external effect.

## 6. Kiểm chứng và phần còn mở

Kiểm duplicate intake/approval/child result, restart khi chờ human, child kết quả đến khác thứ tự, không duplicate publication/HR effect. Đây là yêu cầu correctness của mapping, không yêu cầu nghiên cứu toàn bộ recovery edge case tuần 1. Budget, timeout, lease TTL, retention và SQL driver/migration phải có cấu hình/task owner trước chạy; chưa có con số được duyệt.

Allowed paths khi giao implementation: `backend/task_services/`, `backend/harness/`, `backend/persistence/`, `backend/migrations/` theo owner từng task; tests tương ứng. Không tự tạo hai schema source khác nhau cho [API](004-api-events.md).
