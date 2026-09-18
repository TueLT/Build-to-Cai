# SPEC 005 — Policy framework cho flow tuần 1

> Draft v0.1 · Project Lead owner, BE/AI/DEVOPS review. Nguyên tắc trong [decision note](../decisions/policy-framework-decisions.md) đã xác nhận; interface/action names/P05 bên dưới là proposal. Không xây đầy đủ role matrix hoặc edge case production.

## 1. Boundary framework

| Phần | Trách nhiệm | Không được làm |
| --- | --- | --- |
| Trusted context resolver | Verify identity, resolve initiator/actor/org/task/config/chain | Tin `user_id`, role hoặc quyền do model/client tự khai |
| Policy repository/registry | Versioned role grants, action/resource definition và condition | Dùng prompt/persona/chức danh làm grant |
| Evaluator | Đánh giá policy trên principal/action/resource/context hiện hành | Gọi tool, thay state nghiệp vụ hay cấp quyền ngầm |
| Enforcement point | Gọi evaluator và thực thi verdict trước read/effect/disclosure | Bỏ check vì trước đó admission đã allow |
| Approval service | Resolve human, lưu proposal/revision/decision, báo wakeup | Cho agent approve hoặc coi approve là grant dữ liệu |
| Audit | Ghi actor/target/decision/version/correlation an toàn | Ghi credential hoặc raw data vào log quyền |

Tách decision khỏi enforcement giúp feature mới dùng cùng policy interface. Đây là nguyên tắc được mô tả trong [OPA architecture](https://www.openpolicyagent.org/docs/deploy), **không phải quyết định dùng OPA**. Có thể implement evaluator bằng Python đã chọn nếu đáp ứng contract và được review.

Hiện thực tuần 1 (chốt theo thảo luận 18/09, chưa duyệt): cả sáu phần trong bảng trên là Python module in-process trong `backend/governance/` — không tách policy service, không thêm dependency; evaluator tự viết mỏng sau contract `authorize` (mục 3), thiết kế swap-sang được, tuần 1 không dùng OPA/Cedar/OpenFGA và không decision cache/epoch. Từ attachment RBAC cũ (Proposed, ngoài repo) chỉ giữ bốn hành vi đã có ở trên: fail-closed, `reason_code` an toàn, audit không payload, prompt/persona/văn xuôi không sinh quyền; system mode, timeout tự escalate, delegation time-boxed, deny-wins/grant precedence, role catalog toàn workspace và epoch/revocation SLA đều ngoài tuần 1 — khôi phục chỉ qua quyết định/ADR riêng. Audit ghi thất bại có chặn action hay không chưa chốt (T08). Chi tiết tại [review P05](../reviews/spec005-p05-review-2026-09-18.md).

## 2. Trusted execution context đề xuất

`ExecutionContext`: `context_id`, `org_id`, `initiator_user_id`, `actor_agent_id?`, `actor_chain[]`, `task_id?`, `run_id?`, `conversation_id?`, `task_scope_ref`, `config_version?`. Mọi context luôn có `context_id`/`org_id`/`initiator_user_id`; `task_id`/`run_id`/`conversation_id`/`config_version` chỉ khi gắn run/task; `actor_chain[]` rỗng cho request human thuần — HR đọc notification/approval không cần run (điều chỉnh 18/09, chưa duyệt). `task_scope_ref` là ref tới scope record của task; child run giữ task_scope_ref gốc — "thu hẹp" nằm ở assignment qua allowed input/evidence refs, evaluator check nguồn cụ thể theo assignment khi specialist fetch (điều chỉnh 18/09, chưa duyệt). Context không có bảng riêng tuần 1 — construct per-request từ verified identity và task/run/assignment records; `context_ref` là handle in-process bọc `context_id` (chi tiết [review P05](../reviews/spec005-p05-review-2026-09-18.md) — P05.2, P05.3). Context do backend giữ và lookup bằng ref; không cần đưa mọi metadata nhạy cảm vào model prompt.

Routine resolve creator đang active tại thời điểm chạy. Child run giữ nguyên initiator và task scope hoặc thu hẹp; append actor chain, không lấy quyền của coordinator thay requester. Approver là human trực tiếp giao task trong chuỗi; không suy từ chức danh cao nhất. Nếu không resolve được human hợp lệ thì chặn và báo cấu hình thiếu, không tự broadcast.

Tách ba kiểm tra: **được dùng agent**, **được đọc/làm trên tài nguyên thực tế**, **được nhận kết quả**. `agent.execute` không thay `source.read`. Ràng buộc giữa hai kiểm tra đầu đã chốt theo thảo luận 18/09 (chưa duyệt): **không được xem thì không được gọi** — thiếu quyền `source.read` trên tài nguyên (của requester theo task scope hoặc của agent trên tài nguyên thực tế) thì `agent.execute`/tool call liên quan tài nguyên đó bị chặn ngay tại enforcement trước khi chạy; "được gọi nhưng không được xem" không phải trạng thái hợp lệ, không có phương án chạy xong mới chặn ở bước nhận kết quả. Thiếu quyền xem → access-help request cho human, phần việc liên quan dừng (xem mục 3). Ràng buộc trên áp cho caller; kiểm tra "được nhận kết quả" giữ nguyên semantics. Recipient HR chỉ nhận payload/evidence phù hợp access; việc Giám đốc approve không tự cho HR đọc mọi nguồn. Audience cụ thể phải có trong matrix demo, không tự mở toàn phòng ban.

## 3. Interface đề xuất

`authorize(context_ref, action, resource_ref, payload_digest?) → Decision`

| Decision field | Nghĩa |
| --- | --- |
| `decision_id`, `policy_version`, `evaluated_at` | Bằng chứng quyết định dùng để audit, không phải grant vĩnh viễn |
| `authorization: allow|deny` | Có đủ quyền requester ∩ agent ∩ task scope theo resource/action hiện hành? |
| `approval: not_required|required` | Điều kiện human bổ sung; chỉ có hiệu lực khi authorization allow |
| `reason_code` | Lý do an toàn; không lộ tên/nội dung resource bị cấm cho caller |
| `obligations[]` | Ràng buộc consumer phải thực thi; không hiểu obligation thì chặn |
| `matched_policy` | Ref nội bộ tới grant/role/condition đã quyết định; đi vào audit, không trả ra ngoài (bổ sung 18/09, chưa duyệt) |

Authorization deny → không đọc/gọi model với dữ liệu đó; có thể tạo access-help request cho human, nhưng không biến thành executable approval. Lỗi evaluator/thiếu context → fail closed. Quyền hiện hành được kiểm lại trước effect/resume; policy cache/SLA chưa chọn. Kiểm lại chốt theo thảo luận 18/09, **chưa duyệt** (chi tiết tại [review P05](../reviews/spec005-p05-review-2026-09-18.md) — P05.5): ba thời điểm cụ thể, không quét tổng — mọi fetch re-authorize tại thời điểm fetch (không cache verdict); effect dispatch qua hai gate binding + authorization (mục 5); resume sau access-help re-run đúng check đã fail, không re-scan toàn bộ task scope. Access-help request là notification cho requester + `wait_reason = access` ([003](003-execution-state.md) mục 3) — không phải proposal, không có decision command, không có nút approve vượt deny; thiếu trusted context/evaluator lỗi giữ nguyên fail-closed với `policy.context_unresolved`/`policy.evaluator_error`, không thêm reason code.

Semantics contract đã chốt theo thảo luận 18/09, **chưa duyệt** (chi tiết tại [review P05](../reviews/spec005-p05-review-2026-09-18.md) — P05.2):

- `context_ref` là handle nội bộ do trusted context resolver tạo sau khi verify identity, sống theo request/turn, không serialize ra wire; `authorize` resolve qua resolver; ref unknown/expired → deny `policy.context_unresolved`. Contract không có tham số principal và không bổ sung sau — danh tính chỉ đến từ context; đổi là đổi contract qua ADR.
- `payload_digest?` bắt buộc khi action được registry phân loại là effect (đề xuất hiện tại: `report.publish`, `notification.create`, `task.create`), thiếu → deny `policy.digest_required`; action read kèm digest → deny `policy.unexpected_digest`. Digest tính trên canonical form — parse bằng Pydantic rồi serialize theo field order trước khi hash. Evaluator chỉ ghi digest vào decision làm bằng chứng; khớp revision/payload là việc của approval service (mục 5).
- `approval: required` không phải obligation — caller nhận `required` thì mở proposal qua approval service, không tự thực thi. `obligations[]` là `{type, params}` typed; supported-set khởi điểm rỗng, evaluator chỉ phát type thuộc supported-set, consumer gặp type lạ phải chặn. Deny thì `approval` luôn `not_required`.
- `matched_policy` chỉ đi vào audit; `reason_code` là giá trị duy nhất caller nhận, từ enum đóng namespace `policy.*`: `denied`, `missing_grant`, `context_unresolved`, `unknown_resource`, `digest_required`, `unexpected_digest`, `obligation_unsupported`, `evaluator_error` (tên cụ thể do BE chốt khi review, danh sách chưa phải lựa chọn đã duyệt). `authorize` không throw qua ranh giới contract — mọi đường lỗi trả deny kèm `reason_code`.
- `resource_ref` là `(resource_type, resource_id)` theo registry; `resource_type` ngoài registry → deny `policy.unknown_resource`. Một action/resource mỗi lần gọi, không batch check.
- Mỗi kiểm tra ở mục 2 là một lần `authorize` riêng với `context_ref` của subject tương ứng — caller-side dùng context requester qua actor chain, recipient-side dùng context của recipient; không có check gộp. `authorize` là check đơn tài nguyên; nhu cầu filter/expand theo scope là operation riêng, thêm khi có consumer thật.
- Consumer không cache verdict: decision chỉ có giá trị tại `evaluated_at`; effect/resume luôn gọi lại. FE không gọi `authorize` — chỉ nhận view đã lọc hoặc 403 theo [Spec 004](004-api-events.md).
- Audit ghi bền mọi decision; với effect action, decision evidence ghi cùng transaction với effect intent trước khi effect chạy. Chi tiết đường read-path gắn T08.

Action names tuần 1: `conversation.read/write`, `agent.execute`, `task.read/create`, `source.read`, `knowledge.retrieve`, `report.publish`, `approval.read/decide`, `notification.read/create` (11 action). Classification effect/read và mapping callsite chốt theo thảo luận 18/09, **chưa duyệt** (bảng đầy đủ tại [review P05](../reviews/spec005-p05-review-2026-09-18.md) — P05.3): effect set = `conversation.write`, `agent.execute`, `report.publish`, `approval.decide`, `task.create`, `notification.create` — digest bắt buộc theo quy tắc phía trên; `GET /runs/{id}` không có action riêng, kế thừa `task.read` nếu run có task, ngược lại `conversation.read` trên conversation của run; `GET /stream` không có action riêng, từng event lọc bằng action read của aggregate; `RequestApproval` không cần action vì chỉ chạy sau decision `approval: required`; reply thường của agent nằm trong scope `agent.execute` đã authorize tại admission, chỉ final report đi qua `report.publish`. Resource types tuần 1: conversation, task, agent, source, knowledge, proposal, notification, user (cho recipient check — `CreateHRHandoff` check bằng context HR trên từng ref trong approved payload).

Registry gồm definitions action/resource, classification, conditions và matrix demo — **một policy document versioned duy nhất**; `policy_version` trong Decision trỏ đúng nó, đổi registry cũng bump version (chưa duyệt). Quy tắc cấu trúc — "specialist chỉ qua coordinator", "approver là human trực tiếp giao task" — là condition trong registry, không hardcode ở admission. Tool thực tế map sang action/resource cụ thể qua backend registry; LLM không được tự khai tool là harmless. Không áp mặc định deny thắng/grant precedence phức tạp từ attachment khi chưa review semantics role.

## 4. Điểm enforce tối thiểu

| Boundary | Check |
| --- | --- |
| API intake/read | Identity, conversation participation, target agent/task/notification access; `GET /stream` không có action riêng — từng event lọc bằng action read của aggregate (điều chỉnh 18/09, chưa duyệt) |
| Admission/delegation | Initiator + caller agent + target agent + task scope; specialist chỉ qua coordinator |
| Context Builder | History/config/source/memory refs thuộc scope; nguồn không đáng tin là evidence, không phải instruction cấp quyền |
| SharePoint/KB | Quyền source hiện hành trước passage vào model; app credential đọc được chưa đủ chứng minh user được đọc |
| Model output/effect | Schema + action/resource/args; report recipient và tool target phù hợp scope |
| Approval/HR handoff | Human authority + proposal revision/digest + current authorization + recipient access |

Owner callsite (nhắc 18/09, chốt lại theo [teams](../teams.md) khi duyệt): API intake/read — BE; admission/delegation — Coordination (AI+BE); Context Builder — Agent Runtime (AI); SharePoint/KB — Integrations (DEVOPS+BE); output/effect — Runtime + effect dispatcher (AI+BE); approval/HR handoff — Governance + Task Services (BE).

## 5. Approval contract và mặc định

Đọc/tìm kiếm dữ liệu đã có quyền, phân tích, draft và delegation trong scope: tự thực hiện. Ghi/sửa/xóa hệ thống ngoài, gửi nội dung ra ngoài, publish skill/template hoặc áp dụng agent config: cần approval. Human có thể thêm điểm duyệt. **Flow GSM luôn có điểm duyệt trước task/notification nhân lực**, dù đây là effect nội bộ cAI.

Proposal state proposal: `pending → approved|rejected|superseded`; revision được duyệt phải khớp target/payload. `revise` lưu decision và supersede revision cũ, agent sửa rồi submit revision mới; không tự chạy draft vừa sửa. Approval service lưu `decision_id`; Coordination resume cùng run/wait; effect dispatcher re-check rồi gọi Task Services. `approved` không đồng nghĩa `applied`.

Binding approval chốt theo thảo luận 18/09, **chưa duyệt** (chi tiết tại [review P05](../reviews/spec005-p05-review-2026-09-18.md) — P05.4):

- Approval bind trên bộ (proposal_id, revision, payload_digest, recipient); recipient là field của canonical payload nên digest phủ — đổi recipient = nội dung đổi = revision mới. Mismatch lúc dispatch (revision/digest/recipient/hạn) là condition của grant → deny `policy.missing_grant`, không thêm reason code.
- Approver đọc đủ canonical payload qua `approval.read` với condition `actor = approver_ref`; `payload_summary` chỉ cho notification/feed — vẫn không lộ transcript conversation.
- Chỉ Runtime tạo revision mới, tuần 1 chỉ sau decision `revise` (comment là feedback); human không sửa payload trực tiếp. Approve revision cũ không carry-over sang revision mới; `approval.requested` phát lại mỗi revision; decision append-only.
- Proposal có `expires_at` (mặc định là cấu hình, chưa chọn con số); binding gate kiểm còn hạn khi dispatch. Tuần 1 không có revoke chủ động sau approve — hạn chế đã chấp nhận, cần thì quyết định riêng.
- Không thêm state `applied` vào proposal: "đã áp dụng" đọc từ pending-effect record có receipt liên kết proposal/revision qua `effect_key` ([003](003-execution-state.md) mục 2); UI hiển thị theo `task.created` + `notification.created` khớp correlation ([004](004-api-events.md) mục 3/5).
- Effect dispatch qua hai gate độc lập, đều fail-closed: binding gate — đang `approved`, revision/digest/recipient/hạn khớp, governance recompute digest từ `approved_payload_ref`; authorization gate — `authorize` re-check `task.create` + `notification.create` bằng context HR (P05.5).
- Registry condition (không hardcode, theo mục 3): `approval.decide` luôn `approval: not_required` — chống vòng lặp duyệt chính việc duyệt; `task.create`/`notification.create` của `CreateHRHandoff` không yêu cầu approval mới — condition "có proposal approved khớp binding".
- Decision chỉ nhận từ actor = `approver_ref` hiện hành tại thời điểm quyết; chuỗi giao việc đổi thì resolve lại; một proposal một approver, không quorum.

Recipient access chốt theo thảo luận 18/09, **chưa duyệt** — chọn phương án **(a) approval/handoff không cấp quyền mới**: HR chỉ đọc được những gì đã có quyền theo matrix; handoff check bằng context HR trên từng ref, ref nào thiếu quyền thì cả handoff fail trước transaction (all-or-nothing) → access-help cho requester; không có trạng thái "chạy nửa". Hệ quả: approved payload chứa nội dung tóm tắt đủ cho HR xử lý, không chỉ refs; source refs trong HR task chỉ render khi matrix cho phép — ngược lại ẩn với HR nhưng còn trong audit; `source_task_id` không tự cho quyền đọc task nguồn ([004](004-api-events.md) mục 2); không copy conversation.

Human trực tiếp giao task được nhận request nhưng chỉ quyết định nếu đủ quyền. Human chủ động yêu cầu mới chuyển approval lên cấp trên; không có tự động escalation theo timeout trong baseline đã chốt. Tạm chưa thiết kế cấp thêm quyền, vắng mặt, tự duyệt, quorum hoặc break-glass. Thời hạn wait là configuration cần chọn, không hardcode sample.

## 6. Matrix cần có để chạy demo

Owner điền **resource scope cụ thể** cho: Giám đốc vận hành, human nhân lực, routine creator, Agent 1, coordinator, hai specialist và identity ingestion/connector. Cần xác định conversation/task/report nào HR đọc được, site/docs nào mỗi principal được đọc, ai được `approval.decide`. Đây là cấu hình demo, không phải catalog role toàn doanh nghiệp.

Kiểm: requester deny dù agent allow; agent deny dù requester allow; deny trước context; agent không approve; human sai quyền/revision không resume; approve không cấp thêm access; recipient không nhận nguồn ngoài quyền. Audit gồm IDs/action/resource-ref/version/verdict và correlation; lọc payload nhạy cảm. Allowed implementation: `backend/governance/` và enforcement callsites theo task owner, không rải rule nghiệp vụ riêng ở từng feature.

Matrix demo là phần demo-matrix của policy document versioned (mục 3) — đổi matrix cũng bump `policy_version`; mọi grant liệt kê subject/action/resource cụ thể, **không wildcard "toàn phòng ban"/"toàn workspace"** (chốt 18/09, chưa duyệt). Owner điền giá trị, chain review ký trên giá trị; matrix không chứa role hierarchy/catalog doanh nghiệp — ngoài tuần 1.
