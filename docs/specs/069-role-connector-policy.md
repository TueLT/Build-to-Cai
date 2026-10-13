# SPEC 069 — Policy của role trên từng connector (ma trận "Policy theo actor")

- Trạng thái: **Đã duyệt** — Project Lead duyệt D1–D4 ngày 13/10/2026; câu hỏi còn mở dùng đề xuất mặc định cho tới khi chốt.
- Issue/PR: bổ sung liên kết
- Owner và nhóm phối hợp: bổ sung (BE + FE + Template)
- Người/ngày phê duyệt: Project Lead, 13/10/2026
- Quyết định nền: [ADR 009](../decisions/009-platform-first-scope-reset.md) (Template chỉ chứa cấu hình),
  [policy decisions](../decisions/policy-framework-decisions.md) (quyền run = requester ∩ agent ∩ task; delegation không
  tăng quyền), [Spec 016](016-google-workspace-mcp-and-connector-directory.md) §4 (người dùng tool qua `agent.execute` + tool bind cho agent),
  [Spec 056](056-role-config-tab.md) (sửa role trong `/admin/`, lưu = Template version mới),
  [Spec 063](063-tools-skills-naming-and-capabilities.md) (quy ước tên tool theo namespace),
  [Spec 065](065-tickets-and-admin-assistant.md) (người không có quyền ghi gửi ticket).
- Plan chi tiết: [apps/web/plan-sua-policy-theo-actor.md](../../apps/web/plan-sua-policy-theo-actor.md); Pha 1 (ma trận
  chỉ đọc, chỉ FE) ở [apps/web/plan-policy-theo-actor.md](../../apps/web/plan-policy-theo-actor.md).

## Bối cảnh

Tab Role & quyền có ma trận "Policy theo actor": hàng là role con người và agent, cột là connector (Google tách theo
dịch vụ). Hàng agent tính từ tool/effect đã bind. Hàng Người hiện luôn "Chưa khai" vì platform chưa có khái niệm quyền
của role trên một connector: người dùng tool **chỉ** qua `agent.execute` (grant `agent_tool:<agent>` sinh trong
`build_template_policy`), còn `tool.execute` khai theo role bị `check_template` từ chối.

Spec này cho admin khai mức quyền của **role** trên từng connector; người và agent dùng chung một policy, quyền hiệu
lực = quyền role ∩ quyền agent (cách B của plan).

## Mục tiêu

1. Role trong Template có thể khai mức `none` / `read` / `write` trên từng **đơn vị connector**; không khai = "Chưa khai".
2. Khi người giữ role nhờ agent (kể cả agent con qua delegation) dùng tool connector, tool chỉ dùng được nếu mức của
   role đủ: R/RX cần `read`, W/X (qua effect `kind: tool`) cần `write`.
3. Admin sửa ô hàng Người trên ma trận; một lần **Lưu** = một Template version mới.

## Ngoài phạm vi

- Sửa quyền agent từ ma trận (quyền agent sửa ở tab Template).
- Gắn người vào role (vẫn bằng people file).
- Policy cho tool built-in và corpus (corpus giữ `readers`).
- Policy theo từng người.
- Luồng duyệt riêng cho thay đổi policy (người không có `role.manage` gửi ticket — Spec 065).

## Quyết định đã chốt (Project Lead duyệt 13/10/2026)

| # | Điểm | Quyết định |
| --- | --- | --- |
| D1 | Role chưa khai một đơn vị | **Không giới hạn thêm**: quyền chỉ còn giới hạn của agent (như hiện nay). Template hiện có, fixture và version cũ không đổi hành vi. |
| D2 | Đơn vị policy | **Dịch vụ Google theo namespace tên tool** (`google:<namespace>`); tool MCP khác theo mục danh mục (`server_ref`). |
| D3 | Tool Google tài khoản cá nhân (`account: user`, tiền tố `personal_`) | **Có áp** policy role, chung đơn vị với dịch vụ tương ứng. |
| D4 | Mã từ chối | Lọc grant khi dựng policy; không thêm cổng kiểm ở gateway. Quyết định authorization thiếu grant vì policy role mang `reason_code` `role_connector_denied`; `tool_call` audit giữ `denied`. |

## Thiết kế

### Đơn vị connector

Hàm duy nhất `policy_unit(binding)` ở backend:

| Tool MCP | Đơn vị |
| --- | --- |
| Namespace (`tool_id`, rồi `remote_tool`; bỏ tiền tố `personal_`) là dịch vụ Google đã biết: `drive`, `sheets`, `docs`, `slides`, `forms`, `calendar`, `gmail`, `meet`, `chat`, `tasks`, `contacts`, `keep` | `google:<namespace>` |
| Namespace khác, `server_ref` chứa `google` | `google:<namespace>` |
| Còn lại | `server_ref` (vd. `directory:fleet-db`) |

Tool built-in không có đơn vị và không chịu policy role.

### Dữ liệu Template

`roles.yaml`, trường tùy chọn của role:

```yaml
- role_id: ke-toan
  title: Kế toán viên
  connectors:
    google:calendar: read
    google:gmail: none
```

- `Role.connectors: dict[str, Literal["none", "read", "write"]]`, mặc định rỗng.
- `check_template`: khóa phải là đơn vị của ít nhất một tool MCP trong Template; giá trị trong enum.
- Export/seed round-trip giữ nguyên trường; digest Template đổi theo.

### Áp quyền

Trong `build_template_policy`, khi sinh grant `agent_tool:<agent>` (`tool.execute` + `source.read`) cho member **con
người**:

1. Mức của member trên đơn vị = hợp các role của member: có role chưa khai → không giới hạn; ngược lại mức cao nhất
   (`write` > `read` > `none`).
2. Mức cần: R/RX → `read`; W/X → `write`.
3. Không đủ → không sinh hai grant của tool đó cho member.

Không đổi: grant của agent, gateway, scope. Hệ quả: tool bị chặn không có trong `tool_options` (model không thấy), gọi
vẫn bị `denied` + audit; effect ghi bị chặn không có trong catalog effect của run (model không đề xuất được); scope con
qua delegation hẹp hơn cha nên cũng bị chặn; run đã pin version cũ giữ policy cũ.

### API

| Route | Gate | Nội dung |
| --- | --- | --- |
| `GET /api/v1/admin/role-connector-policy` | `admin.view` trên `org:<org_id>` | `template_version`, `can_manage`, `columns[]` (`key`, `label`, `kind`, `product`, `tool_ids`), `roles[]` (`role_id`, `title`, `levels`), `agents[]` (`agent_id`, `cells{key: {access, capped}}`) |
| `PUT /api/v1/admin/role-connector-policy` | `role.manage` trên `org:<org_id>`; chỉ `local`/`test`/`demo` | body `expected_template_version`, `roles{role_id: {key: level \| null}}` (`null` = xóa khóa); bắt buộc `Idempotency-Key`; trả `template_version`, `digest` |

Lỗi: 403 thiếu quyền; `demo_configuration_only` ở `production`; 409 lệch version hoặc Idempotency-Key dùng cho thao
tác khác; 422 role không tồn tại hoặc khóa không phải đơn vị hợp lệ. Mọi route gọi `PlatformServices.authorize`; có
dòng trong `backend/tests/route_authorization.py`.

### Frontend

Ma trận đọc `GET` trên thay cho tự tính cột. Có `can_manage`: ô hàng Người mở popover Chưa khai / Chặn / Đọc / Đọc ·
ghi, sửa nháp, đếm thay đổi, **Hủy** / **Lưu** (`PUT`); 409 → nạp lại; 422 → báo lỗi. Không có `can_manage` → chỉ đọc.

## Phạm vi file/module

- Backend: `backend/template/connector_units.py` (mới), `backend/template/model.py`, `backend/template/validate.py`,
  `backend/template/policy.py`, `backend/governance/auth/*` (nếu cần cho `reason_code`), `backend/task_services/role_config.py`,
  `backend/api/roles.py`, `backend/api/schemas/*`, `backend/tests/**`.
- Contract: `contracts/openapi.json`, `apps/web/src/api/schema.d.ts`, `apps/web/src/api/client.ts`.
- Frontend: `apps/web/src/components/workspace/PolicyMatrix.tsx`, `policyMatrixModel.ts`, `AdminView.tsx`, i18n vi/en,
  test tương ứng.
- Không sửa: gateway MCP, danh mục connector, Template `green_sm_fleet` và fixture (D1).

## Acceptance criteria

1. Template không khai `connectors` cho ra policy **giống hệt** trước thay đổi (cùng tập grant).
2. Role `google:calendar: read`: người giữ role nhờ agent có tool đọc + effect ghi Calendar → tool đọc dùng được; effect
   ghi không có trong catalog; gọi tool ghi trực tiếp (nếu có) bị `denied`.
3. Role `google:calendar: none`: mọi tool Calendar (kể cả `personal_calendar_*`) bị chặn với người giữ role.
4. Người giữ hai role, một role `none`, role kia chưa khai → không bị chặn; một `read`, một `write` → `write`.
5. Grant của agent và người không giữ role có policy không đổi.
6. Delegation: agent con dùng tool của đơn vị bị chặn cho requester → bị chặn.
7. `check_template` từ chối khóa không phải đơn vị của tool MCP nào trong Template, và giá trị ngoài enum.
8. `PUT` tạo đúng một Template version; audit có actor, version, digest; replay cùng Idempotency-Key trả cùng kết quả.
9. `GET`/`PUT` trả 403 khi thiếu quyền; `PUT` bị chặn ở `production`; route-coverage test qua.
10. Export rồi seed lại Template có `connectors` cho cùng digest.

## Verification

Dự kiến (chưa chạy):

- `npm run test:api` — unit policy (AC 1–7), API (AC 8–9), round-trip (AC 10), route coverage.
- `npm run db:up`, `npm run db:migrate`, `npm run test:db` — gateway/catalog effect/delegation với Template fixture.
- `npm test`, `npm run build` — FE ma trận sửa được.
- Thủ công: `npm run dev:all` với `green_sm_fleet`; đặt một role Calendar `Đọc`, nhờ trợ lý tạo lịch → không có thẻ
  duyệt; đọc lịch vẫn được; tab Audit có quyết định từ chối.

## Câu hỏi còn mở

1. Hiện/sửa `connectors` trong trình sửa Template (Spec 061) hay chỉ ở ma trận? Đề xuất: chỉ ma trận; editor giữ
   nguyên trường khi lưu.
2. Quan hệ với Spec 047 (`resources.yaml`, `principal: role:`): đề xuất tách riêng, xem xét gộp nếu 047 được duyệt.
3. Có cần hiện số người bị ảnh hưởng trước khi Lưu không?

## Kết quả review

Triển khai trên nhánh `fix/admin-ui-tooltips` (13/10/2026), đã chạy:

- `npm run test:api` (DB local qua `npm run db:up`): 2228 passed, 3 skipped — gồm
  `tests/unit/test_role_connector_policy.py` (đơn vị, union, lọc grant, `role_connector_denied`, validate, round-trip) và
  `tests/integration/test_role_connector_policy_api.py` (GET/PUT, 403/409/422, idempotency, sửa role giữ policy, audit).
- `npm test`: 667 passed; `npm run build` qua.
- Xem tay `/admin/` → Role & quyền với `green_sm_fleet`: cột Drive / Sheets / Calendar / fleet-db; đổi một ô → Lưu tạo
  version mới → đặt lại; 820px và chế độ tối.

Chưa kiểm: chạy agent thật (model) để thấy effect ghi bị ẩn với role bị chặn — đã có test catalog/gateway qua grant, chưa
có run thật. Câu hỏi còn mở 1–3 giữ đề xuất mặc định.
