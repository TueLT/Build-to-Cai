# Policy của org — sinh từ Template

Thư mục này không còn file policy nào. Policy của mỗi org được **sinh lúc chạy** từ Template
version hiện hành cùng người được gắn vào role (Spec 009 §4, §9; S2, S8), không viết tay và không
đọc từ file:

- `roles.yaml` của Template khai quyền theo role; lúc load, mỗi grant theo role được mở rộng thành
  grant theo từng principal giữ role đó (`role_memberships` của đúng version). Resource `self` →
  chính principal; `role:<id>` → từng member giữ role; `agent:`, `corpus:`, `tool:` → ID tương ứng.
- Owner rule (S2): mọi user member đọc/xử lý item của chính mình (conversation, request,
  notification, routine, approval mình duyệt, task giao cho/do mình yêu cầu).
- `readers` của corpus trong `corpora.yaml` → `knowledge.retrieve` + `source.read` trên corpus.
- Grant của agent suy ra từ binding (tool, corpus, effect, interaction rule); coordinator kế thừa
  quyền đọc và quyền giao việc của delegate, nhưng vẫn cần interaction rule của chính mình để giao
  việc cho người.
- Người giám sát agent tự có `agent.configure` + `agent.read` trên agent mình giám sát.

Evaluator giữ nguyên ngữ nghĩa: khớp chính xác sau khi mở rộng, không wildcard, fail-closed.
`policy_version` là digest của Template version + member + quy tắc sinh (`backend/template/policy.py`).
Org chưa có Template hiện hành thì mọi thao tác bị từ chối với lỗi `template_not_configured`.

Chi tiết: [docs/implementation/platform-core.md](../../docs/implementation/platform-core.md).
Adapter `FilePolicyRepository` (đọc `<org_id>.json`) chỉ còn dùng trong test cơ chế platform với
policy tổng hợp đặt ở thư mục tạm; API và worker không đọc thư mục này.
