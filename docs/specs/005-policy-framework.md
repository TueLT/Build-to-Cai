# SPEC 005 — Policy framework tuần 1

> v0.2 · 19/09/2026 · Project Lead duyệt hướng sửa trong [ADR 004](../decisions/004-week1-contract-alignment.md). BE/AI/DEVOPS cụ thể hóa registry/matrix trước implementation. Nguyên tắc gốc: [policy decisions](../decisions/policy-framework-decisions.md).

## 1. Boundary và engine

Sáu module in-process trong backend/governance/: trusted context resolver, policy repository/registry, evaluator, enforcement points, approval service, audit. Evaluator Python mỏng sau authorize; chưa cần OPA/Cedar/OpenFGA, decision cache, service riêng hoặc role catalog enterprise. Không import system mode quyền agent độc lập, timeout tự escalate hay break-glass từ attachment cũ.

Resolver xác minh identity và lookup record thật; registry giữ grant/action/resource/condition có version; evaluator chỉ quyết định; enforcement kiểm trước đọc/effect/disclosure; approval lưu human decision; audit lưu bằng chứng an toàn. Prompt/persona/chức danh không sinh quyền. Versioned policy document gồm registry và matrix demo, đổi cả hai đều bump policy_version.

## 2. ExecutionContext và scope

Context có context_id, org_id, initiator_user_id, actor_agent_id?, actor_chain[], run_id?, task_id?, conversation_id?, config_version?, execution_scope_ref?. Resolver dựng per-request/activation từ identity và durable records; không cần bảng ExecutionContext riêng.

execution_scope_ref bắt buộc cho agent execution/effect thuộc run, không phụ thuộc có task_id. Chat dùng request/conversation scope và agent được gọi; task dùng task scope; routine dùng routine scope cùng quyền creator hiện hành; child bằng hoặc hẹp hơn parent qua assignment. Child không hợp quyền của coordinator hoặc đổi initiator. Scope thiếu/không resolve → deny action cần scope, không coi null là unrestricted.

Human GET notification/task/approval có verified viewer context và resource cụ thể, không cần giả run/task/execution scope. Resource membership/ownership vẫn kiểm. Recipient check dựng context recipient chỉ phục vụ đọc/nhận nội dung, không giả rằng HR là người thực hiện create effect.

context_ref là handle in-process không serialize ra wire hoặc checkpoint. Durable command giữ identity/run/scope refs được server attest; worker lookup records và resolve current context lại. Pin config không pin quyền; dequeue/resume kiểm quyền hiện hành. Routine resolve creator lúc chạy, không dùng system authority độc lập.

## 3. authorize và enforcement

authorize(context_ref, action, resource_ref, payload_digest?) → Decision. Decision gồm decision_id, policy_version, evaluated_at, authorization allow/deny, approval not_required/required, reason_code an toàn, obligations[], matched_policy nội bộ cho audit.

- Quyền caller = requester hiện tại ∩ agent ∩ execution scope. Human read không có agent chỉ dùng quyền viewer trên resource.
- Một action/resource mỗi check; caller/recipient check riêng. authorization deny luôn chặn; approval không mở deny. Không hiểu obligation hoặc thiếu context/evaluator lỗi → fail closed.
- Effect action yêu cầu digest canonical payload; read không dùng digest effect. Registry phân loại action, không tin LLM. Pin serializer theo Spec 004; approval service recompute digest để so binding.
- Approval required là field riêng, không obligation; obligations khởi điểm rỗng. Không expose matched_policy hoặc Decision internals ra FE. Consumer không cache verdict như grant lâu dài.
- Effect audit evidence + pending intent phải durable trong cùng transaction trước effect; audit failure chặn effect. Read-path audit failure semantics còn mở T08, phải chốt trước implementation tương ứng. Audit không raw data/credential.

| Boundary | Enforcement |
| --- | --- |
| API/discovery/queue | Identity, org, conversation/resource membership; enqueue/dequeue/cancel đúng caller; human reply đúng wait |
| Admission/delegation | Initiator/caller/target agent/scope; specialist chỉ qua coordinator |
| Context/SharePoint/KB | Current access trước evidence/history/memory vào model; credential connector rộng không chứng minh requester có quyền |
| Model output/tool/report | Validate args/payload + quyền action/recipient, kể cả reply chứa derived data |
| Human approval | Human có quyền, actor = current approver, đọc đủ payload; exact revision |
| Handoff dispatch/read | Binding + caller create authority + recipient disclosure; recheck lúc đọc lại |
| SSE live/replay | Current viewer access trước phát cả metadata; reconnect không phục hồi quyền cũ |
| Agent/routine config | Quyền quản lý, tool/scope không vượt grant; apply config theo approval policy |

Không được đọc nguồn ngoài quyền rồi summarize để gửi lại. Không được dùng admission allow làm quyền vĩnh viễn cho mọi tool/reply. Check data tại thời điểm sử dụng và trước disclosure; scope/config chưa resolve phải chặn phần phụ thuộc.

Action/resource registry tuần 1 mở rộng cho consumer thật của Spec 004/007: conversation read/create/write, agent execute/read/configure, routine read/configure/trigger, request read/cancel/reply, task read/create, source read, knowledge retrieve, report publish, approval read/decide, handoff read, notification read/create/mark-read. Tên enum cuối/classification mapping do BE khóa trước generate schema, không giữ số lượng “11 action” cũ khi API đã mở rộng. GET run kế thừa task/conversation read phù hợp; stream dùng read của aggregate. Không thêm public authorize endpoint.

## 4. Approval binding và payload

Human-only; routing về human trực tiếp giao task theo actor chain. Human phải đủ quyền quyết định, không chỉ có tên trong approver_ref. Chỉ human chủ động yêu cầu mới escalate lên cấp trên; không broadcast hoặc tự escalate timeout.

Proposal state pending → approved/rejected/superseded. Bind proposal_id + revision + digest + recipient + expires_at. Recipient nằm trong canonical payload. ApprovalView trả payload đầy đủ có quyền đọc, không chỉ summary. Runtime sửa sau revise rồi tạo revision mới; old approval không carry-over. Decision append-only, expected_version ngăn race.

expires_at là cấu hình chưa chọn số; khi dispatch recompute digest từ immutable approved_payload_ref và kiểm binding/expiry. Approval approved khác effect succeeded; không thêm applied vào proposal chỉ để thay effect record. Chưa thêm revoke chủ động sau approve; current authorization vẫn kiểm lại, nên quyền bị thu hồi có thể chặn effect đã approve.

approval.decide không yêu cầu approval cho chính nó. Effect có exact approved binding không mở thêm proposal trùng; caller authority vẫn phải allow. Read/search authorized, phân tích/draft/delegation trong scope tự thực hiện; external writes/send/publish skill-template/apply agent config cần approval theo baseline. Flow GSM luôn duyệt trước HR task/notification.

## 5. Ba gate CreateHRHandoff

| Gate | Context / điều kiện |
| --- | --- |
| Binding | Proposal approved, revision/digest/recipient/hạn khớp; không lấy summary thay payload |
| Caller authority | Initiator + actor agent + execution_scope_ref của run: được task.create/notification.create cho target này ở thời điểm dispatch |
| Recipient access | Context HR kiểm toàn bộ nội dung gửi và evidence provenance cần để hiểu nó; không kiểm quyền create thay caller |

Thiếu caller/recipient access → handoff waiting_access + access-help cho human requester; không HR task/notification một phần. Approval không cấp grant. Access-help là notification + wait_reason access, không proposal có nút approve vượt deny. Resume sau cập nhật quyền thật dựng lại current contexts và chạy lại toàn bộ gate cần cho effect.

Trước handoff: thiếu quyền nhận bất kỳ nội dung/evidence bắt buộc thì chặn toàn bộ. Không gửi summary rồi giấu source link. Nếu cần thay payload để bỏ nội dung bị hạn chế, Runtime tạo revision mới để duyệt lại. source_task_id chỉ provenance, không tự grant hoặc bắt HR đọc toàn task nguồn; kiểm nguồn thực sự hỗ trợ nội dung bàn giao, không mọi record nội bộ trong chuỗi trace.

Sau handoff: task.read không tự cho quyền mọi embedded claim. Lưu provenance/access refs cho derived content và kiểm lại khi đọc. Nếu HR mất quyền nguồn bắt buộc của phần nội dung, chặn phần đó (hoặc toàn nội dung nếu không tách được an toàn); không chỉ ẩn link để lộ summary. Outbox/replay không phát payload nhạy cảm đã mất quyền. Đây là current access enforcement, không phải thiết kế SLA revoke toàn enterprise.

Handoff status theo Spec 003/004 cung cấp receipt an toàn cho requester, không lộ notification riêng HR. Task/notification/receipt/outbox commit cùng transaction sau khi các gate pass. Khi trạng thái quyền nằm ở hệ thống ngoài DB, không khẳng định atomic authorization xuyên hệ thống; current read/disclosure checks vẫn bắt buộc.

## 6. Matrix và kiểm chứng

Matrix demo phải điền actor/resource cụ thể: vận hành, HR, routine creator, Agent 1/coordinator/hai specialist, ingestion identity, người quản lý config. Grant versioned, không wildcard toàn workspace. Các giá trị, SSO/connector consent, approver authority và field scopes còn cần owner chốt; không tự tạo role/grant để demo pass.

Kiểm: requester deny dù agent allow; HR allow không bù caller deny; thu hồi quyền sau approve; sai revision/recipient/digest; human sai approver; source deny trước context; derived payload HR deny trước/sau handoff; audit failure effect; queued work re-authorize; config/tools không nâng quyền. Test implementation chưa chạy qua PR docs.
