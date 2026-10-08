# SPEC 061 — Màn Cấu hình Template và quản trị thành viên (`/template`, `/members`)

- Trạng thái: **Draft, chờ Project Lead duyệt**. Code đã implement kèm test trên nhánh `feat/template-config-editor`, chỉ merge sau khi spec được duyệt. Spec mở rộng [Spec 056](056-role-config-tab.md) (chỉ role) sang phần còn lại của Template, và mở lại việc gắn người vào role mà Spec 056 §Ngoài phạm vi và AGENTS.md đang hoãn (chờ SSO). Thuộc phạm vi Template (Scope §5).
- Yêu cầu từ người giao task (06/10/2026): áp màn mock "Cấu hình Template" vào code, nối backend; cho admin sửa được ở **Sơ đồ** và **Thành viên** (`/members`). Cập nhật cùng ngày: màn là **một mục riêng ở thanh bên trái** (`/template`), giao diện theo đúng file mock `index.html` (bố cục 3 cột, tab Biểu mẫu/YAML, ghi chú thay đổi bắt buộc, lịch sử).
- Quyết định nền: [ADR 009](../decisions/009-platform-first-scope-reset.md) (Template là dữ liệu, DB là nguồn sự thật, mỗi lần lưu là version mới), [Spec 056](056-role-config-tab.md), [Spec 057](057-google-sign-in-and-meetings.md) (tiền lệ dùng `role.manage` cho việc quản người của org), [Spec 058](058-template-change-requests.md), [policy decisions](../decisions/policy-framework-decisions.md).

## Điểm cần Project Lead xác nhận

Các điểm dưới đây là quyết định tạm của người triển khai, chưa được xác nhận:

1. **Quyền:** dùng lại `role.manage` trên `org:<org_id>` làm quyền ghi cho cả hai tính năng, như Spec 057 đã làm với liên kết Google. Không thêm action. Nếu muốn tách `template.manage` thì đổi registry, `DERIVATION_VERSION` và `roles.yaml` của ba Template.
2. **Gắn người vào role qua UI** (thêm/sửa/gỡ người, role, tuyến báo cáo, người giám sát) trái với câu "gắn người vào role vẫn bằng seed people file" trong AGENTS.md. Spec này cho phép, chỉ ở `local`/`test`/`demo`.
3. **Không tạo/xóa agent và không đổi kết nối tool ở đây.** Tạo agent, bật/tắt agent giữ ở Spec 014; kết nối connector giữ ở Spec 016 (`connector.manage`). Màn mới chỉ sửa nội dung.

## Mục tiêu

- Admin sửa gần như mọi file của Template (trừ `eval/` và `fixtures/`), cả vai trò và người, trong một màn riêng, xem từng thay đổi trước/sau, ghi chú lý do, lưu một lần thành **một Template version mới**.
- Admin thêm/sửa/gỡ thành viên (người) và chỉnh tuyến báo cáo ngay trên Danh bạ và Sơ đồ.
- Mọi thay đổi có validate, version bất biến, audit; không ghi đè thay đổi của người khác.

## Ngoài phạm vi

- Gửi yêu cầu cho admin duyệt (Spec 058) cho màn mới. Người không có `role.manage` chỉ thấy thông báo không đủ quyền.
- Sửa `eval/`, `fixtures/`, `tool_manifests`, `template_id`, `org_id`, danh mục connector của deployment.
- Tab "Role & quyền" của Spec 056 vẫn giữ nguyên; màn mới sửa role cùng các mục khác trong một version.
- Kéo-thả trên sơ đồ. Đổi tuyến báo cáo làm bằng ô chọn.

## 1. Quyền và môi trường

- Đọc `GET /admin/template-config` và ghi cần `role.manage` trên `org:<org_id>` (nội dung gồm instructions của agent nên không dùng `admin.view`). Quyền ghi theo từng agent: sửa một agent còn cần `agent.configure` trên agent đó (Spec 014 Q8a). Mọi route qua `PlatformServices.authorize`, decision nào cũng ghi audit; thêm dòng vào `backend/tests/route_authorization.py`.
- Ghi chỉ chạy ở `local`/`test`/`demo`; `production` → 403 `demo_configuration_only`.
- Org lấy từ principal của caller; admin org này không thao tác được org khác.

## 2. Cấu hình Template

| Route | Gate | Hành vi |
| --- | --- | --- |
| `GET /api/v1/admin/template-config` | `role.manage` | Nội dung Template hiện hành, gồm `roles` và `people` (người + người giám sát từng agent), + `options` (model, tool built-in, role) |
| `PUT /api/v1/admin/template-config` | `role.manage` (+ `agent.configure` mỗi agent đổi) | Thay các mục gửi lên, tạo Template version mới |

- Body `PUT`: `expected_template_version`, `note` (lý do, tối đa 500 ký tự) và các mục tùy chọn. Mục vắng mặt = giữ nguyên. Mục có mặt thay thế toàn bộ mục đó. Mục: `name`, `description`, `shared_instructions` (AGENTS.md), `agents`, `skills`, `corpora`, `tools`, `effects`, `roles`, `rules`, `rooms`, `triggers`, `people`. Phần tử có đúng hình dạng file YAML tương ứng (`template.model`); `people` là `{people: [...], supervisors: [...]}` đúng hình dạng people file.
- Bắt buộc `Idempotency-Key`; lệch version → 409; replay trả cùng receipt.
- Khóa: tập `member_id` của agent không đổi và `disabled` không đổi (422 `agent_set_locked`); tập binding tool, `connector`, `params` không đổi (422 `tool_binding_locked`). Chỉ `description`, `result`, `source` của tool sửa được.
- Đổi `roles` hoặc `people`: hồ sơ người dựng lại bằng `bind_people` (role có trong Template, không vòng báo cáo, người giám sát giữ đúng `supervisor_role`) và ghi cùng version (`TemplateStore.append_people_version`). Người bị gỡ chuyển principal `disabled`; người thêm lại được bật lại. Chặn (409): tự gỡ mình, gỡ hay hạ quyền người quản trị cuối cùng (người giữ role cấp `role.manage`). Role còn người giữ hoặc còn được tham chiếu bị 422 (`bind_people` / `check_template`).
- Validate bằng `check_template` trên nội dung mới (tham chiếu chéo, matrix, secret scan…). Lỗi → 422 `invalid_configuration` kèm đường dẫn trường. Đổi `supervisor_role` của agent mà người giám sát hiện tại không giữ role đó → 409.
- Không có thay đổi nào → 422 `no_changes`.
- Version mới giữ member và role membership như version gốc (`TemplateStore.append_edited_version`); corpus registry ghi lại cho version mới; routine sinh từ `triggers` được đồng bộ (tạo/cập nhật/tắt) như lúc seed.
- `note` lưu ở cột mới `template_versions.change_note` (migration `0055`, NULL với version do seed/CLI), hiện ở `GET /admin/template-versions` (`note`). Không thuộc nội dung Template nên không đổi digest.
- Audit `template_config.saved` (`resource_type=template`, `reason_code=template_version_<n>`).

## 3. Quản trị thành viên

Người (principal kind `user`) nằm ngoài nội dung Template: `member_profiles`, `role_memberships` theo version. Vì vậy mỗi lần sửa người cũng là một Template version mới (nội dung Template giữ nguyên, hồ sơ người đổi).

| Route | Hành vi |
| --- | --- |
| `POST /api/v1/admin/members` | Thêm người: `member_id` (slug, định danh toàn cục), `display_name`, `role_ids`, `reports_to`, `availability`, `position`, `responsibilities` |
| `PUT /api/v1/admin/members/{member_id}` | Người: thay các trường trên (`member_id` bất biến). Agent: chỉ `reports_to` (agent cha) và `supervisor_id` (người giám sát) |
| `DELETE /api/v1/admin/members/{member_id}?expected_template_version=` | Gỡ người khỏi version mới, principal chuyển `disabled` (lịch sử run, audit giữ nguyên) |

- Gate, môi trường, `Idempotency-Key`, `expected_template_version` như §2. Thêm lại `member_id` đã gỡ trong cùng org thì principal được bật lại.
- Validate dùng lại `template.people.bind_people`: role phải có trong Template, người không báo cáo cho agent, không có vòng báo cáo, người giám sát phải giữ `supervisor_role` của agent.
- Chặn xóa (409): chính caller; người đang giám sát agent; người còn có người báo cáo; người cuối cùng giữ role cấp `role.manage`.
- Đổi `reports_to` của agent sửa `agents[].reports_to` trong nội dung Template (validate bằng `check_template`) cùng version.
- Audit `member.created` / `member.updated` / `member.deleted`.

## 4. FE

- **Mục riêng "Cấu hình Template" ở thanh bên trái** (`/template`), cùng điều kiện hiện với "Quản trị"; server kiểm `role.manage` khi mở (403 → thông báo thiếu quyền).
- Giao diện theo file mock `index.html`, bố cục 3 cột:
  - **Trái:** các file của Template theo nhóm (Template, Người dùng, Agent, Tri thức và công cụ, Hành động và quyền, Phòng/quy tắc/lịch, Kỹ năng); chấm báo mục đã đổi hoặc có lỗi.
  - **Giữa:** tab "Biểu mẫu" (form theo từng file, mục danh sách dạng accordion có nhãn "Đã đổi"/"Cần sửa") và tab "YAML (nâng cao)" (nội dung file nháp, chép được).
  - **Phải:** "Thay đổi chưa lưu" theo từng trường (trước/sau), danh sách lỗi bấm để tới mục lỗi, ô **Ghi chú thay đổi (bắt buộc)**, nút "Lưu thành v(N+1)", "Hủy thay đổi" có bước xác nhận, "Đã lưu trong phiên này".
  - Thanh trên cùng: tên Template, trạng thái ("Không có thay đổi so với vN" / "N thay đổi chưa lưu" / "N lỗi cần sửa") và "vN đang áp dụng".
- Khác file mock theo yêu cầu sau đó của người giao task: giải thích hiện khi rê chuột vào ⓘ (không hiện sẵn dưới ô), trường nhiều giá trị là dropdown tích chọn nhiều mục liên tiếp.
- Khác file mock vì quy tắc của platform: không thêm/xóa agent và tool, không sửa kết nối của tool (chỉ đọc, kèm hướng dẫn sang tab Kết nối); mã của mục đã lưu không đổi được.
- **`/members` Danh bạ:** người có `role.manage` thấy nút "Thêm thành viên", và "Sửa"/"Gỡ" mỗi người (dò quyền bằng `GET /admin/roles` như Spec 057).
- **`/members` Sơ đồ:** chọn một nút thì hiện khung "Chỉnh sửa" với ô "Báo cáo cho" (người: danh sách người; agent: danh sách agent) và "Người giám sát" (agent).

## 5. Chấp nhận

- Integration (`tests/integration/test_template_config.py`): quyền (admin 200; manager/no-role 403; admin org khác chỉ thấy org mình); sửa agent/skill/corpus/effect/room/trigger/rule/AGENTS.md tạo version mới và đọc lại đúng; role và người (thêm, gỡ, người giám sát) cùng một version, grant mới hiệu lực ngay; chặn gỡ role còn người giữ, tự gỡ mình, người quản trị cuối; tập agent/tool bị khóa; lỗi validate 422 có đường dẫn; lệch version 409; idempotent replay; `no_changes`; `triggers` đồng bộ routine; `note` lưu và hiện trong lịch sử; audit. `test_migrations.py`: `0055` upgrade/downgrade.
- Integration (`tests/integration/test_member_admin.py`): thêm/sửa/gỡ người, grant mới có hiệu lực, các ràng buộc xóa, đổi `reports_to` agent, bật lại principal.
- Route-coverage: 5 route mới có entry.
- FE (Vitest): màn Cấu hình Template (bố cục 3 cột, thay đổi trước/sau, ghi chú bắt buộc, tích nhiều mục, ⓘ, thêm mục có lỗi chặn lưu, role + người một lần lưu, YAML, hủy, 409, 403), Danh bạ (thêm/sửa/gỡ), Sơ đồ (đổi người báo cáo).

## 6. Hạn chế đã biết

- Lưu tạo version mới mỗi lần, kể cả khi chỉ đổi người; không có draft/approval (như Spec 056). Màn mới dùng chuỗi tiếng Việt cố định như file mock, chưa có bản dịch tiếng Anh (chỉ nhãn mục sidebar và tiêu đề trang có i18n).
- Ghi cả mục: hai admin sửa cùng lúc thì người lưu sau nhận 409 và phải tải lại.
- Chưa có gửi yêu cầu duyệt cho người không có `role.manage`.
