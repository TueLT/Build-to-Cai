# SPEC 056 — Tab Role config trong /admin/ (quản trị role + permission của org)

- Trạng thái: **Draft — chờ Project Lead duyệt**. Code đã implement kèm test; merge chỉ sau khi spec được duyệt vì nội dung mở rộng quyết định "dashboard chỉ đọc" của [Spec 013](013-admin-dashboard.md) và thuộc phạm vi Template (Scope §5).
- Quyết định đã xác nhận với người yêu cầu task (04/10/2026): (1) lưu = tạo Template version mới, không store runtime riêng; (2) phạm vi chỉ role + permission, không gắn người vào role (vẫn hoãn theo scope, chờ SSO); (3) lưu trực tiếp không qua draft/approval, như config editor; (4) action gate mới `role.manage`, không tái dùng `admin.view`.
- Quyết định nền: [ADR 009](../decisions/009-platform-first-scope-reset.md), [Spec 013](013-admin-dashboard.md), [Spec 016](016-google-workspace-mcp-and-connector-directory.md) (pattern ghi Template version mới), [policy decisions](../decisions/policy-framework-decisions.md).

## Mục tiêu

- Admin/manager của org tạo, sửa, xóa role và khai permission cho từng role ngay trong `/admin/`, không cần sửa `roles.yaml` rồi seed lại.
- Mỗi thay đổi là một Template version mới: bất biến, có digest, audit, diff được và chạy được `template:export`.

## Ngoài phạm vi

- Gắn/người giữ role (assignment người vào role) — hoãn theo scope tới khi có SSO.
- Thay đổi `roles.yaml` của repo bằng API này (export bằng CLI vẫn là đường chính thức để lấy file).
- Sửa member, agent, binding tool, effect, interaction rule.

## 1. Quyền

- Action mới `role.manage` trên resource type `ROLE`, `resource_id` = org ID; Template khai `{action: role.manage, resource: org:<org_id>}` (chỉ org của chính Template). `DERIVATION_VERSION` 11 → 12.
- Đọc (`GET /api/v1/admin/roles`) cần `admin.view` như các tab dashboard khác; ghi (POST/PUT/DELETE) cần `role.manage`. Mọi route qua `PlatformServices.authorize`, decision nào cũng ghi audit; entry trong `backend/tests/route_authorization.py`.
- `role.manage` không cấp quyền đọc nội dung nào khác (khác `admin.view`, không kéo theo `connector.manage` hay `agent.create`).
- Ghi chỉ chạy ở `local`/`test`/`demo`; `production` → 403 `demo_configuration_only`, như config editor và connector.

## 2. Route

| Route | Gate | Hành vi |
| --- | --- | --- |
| `GET /api/v1/admin/roles` | `admin.view` | Role + permission theo Template version hiện hành, kèm `can_manage` (probe `role.manage`, có audit) để FE bật/tắt chế độ sửa |
| `POST /api/v1/admin/roles` | `role.manage` | Tạo role; body gồm `role_id`, `title`, `responsibilities`, `reports_to`, `permissions[]`, `expected_template_version` |
| `PUT /api/v1/admin/roles/{role_id}` | `role.manage` | Sửa role — replace toàn bộ trường khai được; `role_id` bất biến (được member/interaction/effect/rule tham chiếu) |
| `DELETE /api/v1/admin/roles/{role_id}?expected_template_version=` | `role.manage` | Xóa role khi không còn ràng buộc (xem §4) |

- Mutation bắt buộc `Idempotency-Key` (bảng `idempotency_keys`, replay trả cùng receipt, không tăng version).
- `expected_template_version` lệch version hiện hành → 409 (như config editor/connector) để không ghi đè thay đổi của người khác.

## 3. Lưu = Template version mới

- Role là dữ liệu Template (ADR 009 §2): mỗi lần tạo/sửa/xóa, service dựng lại nội dung `roles` của version hiện hành, validate, rồi `TemplateStore.append_edited_version` trong cùng transaction (có `lock_org`). `template_versions` bất biến; `template_current` trỏ version mới; member + `role_memberships` được sao chép nguyên từ version gốc.
- Run đang chạy giữ grant theo version đã pin (config pinning); policy mới có hiệu lực với request mới.
- Không có draft/approval cho thay đổi role; validation + version + audit là kiểm soát (giống config editor). Audit event: `role.created` / `role.updated` / `role.deleted`, `resource_type=role`, `reason_code=template_version_<n>`.

## 4. Validate và ràng buộc xóa

- Tái dùng `template.validate` trên nội dung Template mới: `role_id` duy nhất và chung namespace với agent; `reports_to` là role con người, không có chu trình; matrix action ↔ tiền tố resource; `tool.execute` bị từ chối theo role (Spec 016 §4); `org:` chỉ nhận `admin.view`, `agent.create`, `connector.manage`, `role.manage` trên org của chính Template. Lỗi → 422 `invalid_configuration` kèm đường dẫn trường.
- Xóa role bị chặn 409 conflict kèm message nêu rõ ràng buộc khi: (a) role đang cấp `role.manage`
  (tránh tự khóa mình khỏi màn quản trị; gỡ quyền bằng PUT vẫn làm được, có audit); (b) còn member giữ
  role (danh sách member nêu trong message); (c) còn tham chiếu trong Template: `supervisor_role`,
  interaction rule, approval rule, effect `recipient_role`, corpus `readers`, room `roles`.

## 5. FE — tab "Role & quyền" trong `/admin/`

- Tab mới sau "Kết nối (MCP)". Ẩn/hiện tab theo `admin.view` như các tab khác; `can_manage` trong response bật/tắt chế độ sửa.
- Bảng role: `role_id`, `title` + `responsibilities`, `reports_to`, chip `action → resource`; nút Tạo/Sửa/Xóa khi `can_manage`.
- Form sửa/tạo: `role_id` (khóa khi sửa), `title`, `responsibilities`, `reports_to` (dropdown role), editor permission (dropdown action — ảnh của registry, kèm gợi ý tiền tố hợp lệ; ô resource có validate pattern phía FE; server vẫn là thẩm quyền cuối).
- Xóa qua hộp thoại xác nhận. Sau mỗi lần lưu hiện "Template version mới: vN" và tải lại danh sách.

## 6. Chấp nhận

- Integration (`tests/integration/test_role_config.py`): quyền đọc/ghi đúng, org isolation, CRUD tạo version mới, idempotent replay, 409 conflict, 422 `tool.execute`, 409 xóa role có ràng buộc, audit, grant mới hiệu lực ngay cho member giữ role.
- Unit (`tests/unit/test_role_admin.py`): registry action, chỉ `org-admin` giữ `role.manage`, validate `org:` resource, guard xóa.
- Route-coverage: 4 route mới có entry, member không role bị 403, không danh tính 401.

## 7. Hạn chế đã biết

- Người giữ role không sửa được từ đây (member/assignment) — phải seed people file rồi seed lại version mới.
- Không sửa được `role_id` sau khi tạo (định danh được tham chiếu rộng); muốn đổi tên thì tạo role mới + gỡ role cũ sau khi hết tham chiếu.
- Save tạo version mới cả khi nội dung không đổi (digest trùng version trước) — chấp nhận để ngữ nghĩa lưu rõ ràng, có audit.
