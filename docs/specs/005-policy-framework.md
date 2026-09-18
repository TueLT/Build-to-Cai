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

`ExecutionContext`: `context_id`, `org_id`, `initiator_user_id`, `actor_agent_id?`, `actor_chain[]`, `task_id?`, `run_id`, `conversation_id?`, `task_scope_ref`, `config_version`. Context do backend giữ và lookup bằng ref; không cần đưa mọi metadata nhạy cảm vào model prompt.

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

Authorization deny → không đọc/gọi model với dữ liệu đó; có thể tạo access-help request cho human, nhưng không biến thành executable approval. Lỗi evaluator/thiếu context → fail closed. Quyền hiện hành được kiểm lại trước effect/resume; policy cache/SLA chưa chọn.

Action names proposal cho tuần 1: `conversation.read/write`, `agent.execute`, `task.read/create`, `source.read`, `knowledge.retrieve`, `report.publish`, `approval.read/decide`, `notification.read/create`. Tool thực tế map sang action/resource cụ thể qua backend registry; LLM không được tự khai tool là harmless. Không áp mặc định deny thắng/grant precedence phức tạp từ attachment khi chưa review semantics role.

## 4. Điểm enforce tối thiểu

| Boundary | Check |
| --- | --- |
| API intake/read | Identity, conversation participation, target agent/task/notification access |
| Admission/delegation | Initiator + caller agent + target agent + task scope; specialist chỉ qua coordinator |
| Context Builder | History/config/source/memory refs thuộc scope; nguồn không đáng tin là evidence, không phải instruction cấp quyền |
| SharePoint/KB | Quyền source hiện hành trước passage vào model; app credential đọc được chưa đủ chứng minh user được đọc |
| Model output/effect | Schema + action/resource/args; report recipient và tool target phù hợp scope |
| Approval/HR handoff | Human authority + proposal revision/digest + current authorization + recipient access |

## 5. Approval contract và mặc định

Đọc/tìm kiếm dữ liệu đã có quyền, phân tích, draft và delegation trong scope: tự thực hiện. Ghi/sửa/xóa hệ thống ngoài, gửi nội dung ra ngoài, publish skill/template hoặc áp dụng agent config: cần approval. Human có thể thêm điểm duyệt. **Flow GSM luôn có điểm duyệt trước task/notification nhân lực**, dù đây là effect nội bộ cAI.

Proposal state proposal: `pending → approved|rejected|superseded`; revision được duyệt phải khớp target/payload. `revise` lưu decision và supersede revision cũ, agent sửa rồi submit revision mới; không tự chạy draft vừa sửa. Approval service lưu `decision_id`; Coordination resume cùng run/wait; effect dispatcher re-check rồi gọi Task Services. `approved` không đồng nghĩa `applied`.

Human trực tiếp giao task được nhận request nhưng chỉ quyết định nếu đủ quyền. Human chủ động yêu cầu mới chuyển approval lên cấp trên; không có tự động escalation theo timeout trong baseline đã chốt. Tạm chưa thiết kế cấp thêm quyền, vắng mặt, tự duyệt, quorum hoặc break-glass. Thời hạn wait là configuration cần chọn, không hardcode sample.

## 6. Matrix cần có để chạy demo

Owner điền **resource scope cụ thể** cho: Giám đốc vận hành, human nhân lực, routine creator, Agent 1, coordinator, hai specialist và identity ingestion/connector. Cần xác định conversation/task/report nào HR đọc được, site/docs nào mỗi principal được đọc, ai được `approval.decide`. Đây là cấu hình demo, không phải catalog role toàn doanh nghiệp.

Kiểm: requester deny dù agent allow; agent deny dù requester allow; deny trước context; agent không approve; human sai quyền/revision không resume; approve không cấp thêm access; recipient không nhận nguồn ngoài quyền. Audit gồm IDs/action/resource-ref/version/verdict và correlation; lọc payload nhạy cảm. Allowed implementation: `backend/governance/` và enforcement callsites theo task owner, không rải rule nghiệp vụ riêng ở từng feature.
