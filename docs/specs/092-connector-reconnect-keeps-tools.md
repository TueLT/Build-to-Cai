# SPEC 092 — Ngắt và kết nối lại tài khoản không đụng tới tool của agent

- Trạng thái: **Approved** 20/10/2026. Owner duyệt hướng đề xuất ("yes to all") và yêu cầu triển khai, merge, deploy.
- Issue/PR: PR #233
- Owner và nhóm phối hợp: BE (connector), FE (màn Kết nối)
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead, 20/10/2026 (trong thread)
- Quyết định nền: [Spec 016](016-google-workspace-mcp-and-connector-directory.md) (màn Kết nối, bật/tắt),
  [Spec 018](018-google-connector-org-oauth.md) (tài khoản Google của org), [Spec 032](032-per-user-google-oauth.md)
  (tài khoản cá nhân), [Spec 087](087-template-definitions-and-spaces.md) §8, §11 (kết nối ở org gốc, org gốc chạy Template
  quản trị).
- Nghiên cứu: `/mnt/project-files/specs/drafts/ux-r228-spec-notes.md` §1 (Zapier, Make, Power Automate, Copilot Studio).

## Bối cảnh

UX test trên prod sau PR #228 (finding 1): bấm "Ngắt kết nối" Google gỡ mọi tool Drive/Sheets khỏi 5 agent GSM; kết nối lại
chỉ thêm lại binding (tool ghi không được chọn sẵn, mapping viết tay như `sheets_read` → `sheets_read_rendered` mất),
không trả tool về agent, và không báo admin. Nút "Kết nối lại" (chỉ đăng nhập lại, giữ binding) đã có nhưng chỉ hiện sau
khi một lời gọi tool gặp `invalid_grant`, nên lúc token hết hạn mà chưa ai gọi thì admin chỉ thấy "Ngắt kết nối". Từ PR
#228, trang Kết nối của org gốc sửa Template quản trị, còn GSM là định nghĩa org gốc sở hữu: bấm "Kết nối" để sửa Google
lại mở hộp thoại thêm tool vào Template quản trị.

Sản phẩm khác (Zapier, Make, Power Automate, Copilot Studio) đều tách hai việc: đăng nhập lại tại chỗ giữ mọi automation
đang dùng kết nối; xóa kết nối là thao tác riêng, báo trước những gì đang dùng nó, hoặc giữ automation và đánh dấu hỏng.

## Mục tiêu

1. Ngắt tài khoản (org hoặc cá nhân) chỉ thu hồi token. Binding, manifest, tool của agent và effect giữ nguyên; lời gọi
   tool trả lỗi nói rõ tài khoản chưa kết nối và ai sửa.
2. "Kết nối lại" luôn có khi connector đang được dùng, kể cả lúc trạng thái còn `connected`.
3. Admin thấy những gì đang dùng connector trước khi ngắt hoặc gỡ: agent trong Template org đang chạy, và agent trong các
   định nghĩa org sở hữu (kèm space đang chạy định nghĩa đó).
4. Ở org gốc, kết nối lại Google cho space không mở hộp thoại thêm tool vào Template quản trị.

## Ngoài phạm vi

- Không đổi cách bật tool (`enable`), không thêm alias khi bật.
- Connector không có tài khoản (`org_oauth`/`user_oauth` đều false): "Ngắt kết nối" vẫn gỡ binding như cũ, chỉ thêm danh
  sách agent bị ảnh hưởng vào hộp thoại xác nhận.
- Không sửa dữ liệu prod đã hỏng từ trước (GSM thiếu tool ghi Sheets từ v2): việc đó là nạp lại định nghĩa từ repo, làm
  riêng khi owner đồng ý.

## 1. Backend

- `disable` (`backend/task_services/connectors.py`):
  - Mục `org_oauth`: thu hồi + xóa token của org (như `_unlink_account` hiện nay), audit `connector.account_unlinked`,
    **không** ghi Template version. Receipt: `template_version` = version hiện hành, `enabled` = còn binding hay không,
    `tool_ids: []`, `removed_from_agents: []`, `account_unlinked`.
  - Mục `user_oauth`: thu hồi token của mọi người đã liên kết (Spec 032 Q8), không ghi version.
  - Không có tài khoản nào để ngắt (đã `not_connected`, không user nào liên kết) → 409 như "chưa bật" hiện nay.
  - Mục không có tài khoản: giữ hành vi cũ (gỡ binding, tool khỏi agent, effect `kind: tool`).
- Lời gọi tool gặp mã server `google_not_connected` hoặc `google_reauth_required`
  (`backend/integrations/mcp_gateway.py`): thêm một limitation cố định cho model: kết nối Google của tổ chức chưa có hoặc
  đã hết hạn, admin bấm "Kết nối lại" ở Quản trị › Kết nối; không phải requester thiếu quyền.
- `listing`: mỗi mục thêm `used_elsewhere`: các định nghĩa Template org sở hữu (khác Template org đang chạy, version mới
  nhất) có binding của connector, mỗi định nghĩa gồm `template_id`, `name`, `version`, `agents` (id + tên hiển thị các agent
  dùng tool của connector) và `spaces` (tên các space đang chạy định nghĩa đó). Org con (space) trả danh sách rỗng.
- `enable`, `_unlink_account`, `_unlink_user_accounts` dùng `_connection_org(org)` như `listing`/`link`.

## 2. Frontend (`apps/web/src/components/workspace/ConnectionsView.tsx`)

- "Đang được dùng" = `enabled` hoặc `used_elsewhere` khác rỗng.
- Hộp thoại chi tiết của connector có tài khoản org, đang được dùng:
  - `connected` → nút phụ "Kết nối lại" (đăng nhập lại, giữ binding) + "Ngắt kết nối".
  - `not_connected` / `reauth_required` → nút chính "Kết nối" / "Kết nối lại", chỉ chạy luồng đăng nhập.
  - Nút "Thêm tool vào Template này" (hộp thoại chọn tool hiện nay) chỉ khi `enabled` = false.
- Quay về từ màn đăng nhập: chỉ tự mở hộp thoại chọn tool khi connector chưa được dùng ở đâu.
- Hộp thoại chi tiết có mục "Đang dùng ở" liệt kê agent của Template này (từ `bound_agents`) và của từng định nghĩa kèm
  space.
- Xác nhận ngắt kết nối:
  - Connector có tài khoản: "Chỉ ngắt tài khoản. Agent giữ nguyên tool; tool sẽ báo chưa kết nối cho tới khi bấm Kết nối
    lại." kèm danh sách nơi đang dùng.
  - Connector không có tài khoản: giữ câu cũ (gỡ tool khỏi agent), kèm danh sách agent bị gỡ.
- Thông báo sau khi ngắt: "Đã ngắt tài khoản" (không nói tới version mới khi không có version mới).

## Phạm vi file/module

`backend/task_services/connectors.py`, `backend/integrations/mcp_gateway.py`, `backend/api/schemas/` (view connector),
`contracts/openapi.json`, `apps/web/src/api/schema.d.ts` (sinh lại), `apps/web/src/components/workspace/ConnectionsView.tsx`,
`apps/web/src/i18n/locales/vi.ts`, `en.ts`, test tương ứng.

## Dependency và contract

- `ConnectorView` thêm `used_elsewhere` (mặc định rỗng). Receipt của `disable` giữ shape, ý nghĩa đổi như §1.
- Không migration. Run đang chạy không đổi.

## Acceptance criteria

1. Ngắt Google (org) khi Template có binding: không có Template version mới; agent giữ tool; audit
   `connector.account_unlinked`; trạng thái tài khoản `not_connected`; nút "Kết nối" chỉ đăng nhập.
2. Ngắt connector cá nhân: token mọi user bị thu hồi, binding giữ.
3. Ngắt connector không có tài khoản: hành vi cũ, hộp thoại liệt kê agent bị gỡ tool.
4. Tool Google gặp `google_not_connected`: kết quả lỗi có limitation nói admin bấm Kết nối lại.
5. Org gốc chạy Template quản trị, sở hữu định nghĩa có binding Drive: `used_elsewhere` liệt kê định nghĩa, agent và
   space; kết nối lại từ trang này không mở hộp thoại chọn tool.
6. Connector `connected` đang được dùng luôn có nút "Kết nối lại".

## Verification

- Unit/integration: `backend/tests/integration/test_connectors*.py` (ngắt org/user/không tài khoản, `used_elsewhere`),
  test gateway cho limitation; Vitest cho `ConnectionsView`.
- Browser pass (Playwright): trang Kết nối của admin org gốc, mở chi tiết Google, thấy "Đang dùng ở", ngắt rồi thấy
  "Kết nối", tool của agent còn trong màn Agent.

## Kết quả review

- Triển khai ở PR #233: `disable` của connector có tài khoản chỉ thu hồi token (org: `_unlink_account`, user:
  `_unlink_user_accounts`), không ghi version, receipt `tool_ids: []`; `used_elsewhere` trên `GET /connectors`
  (`_other_definitions`, `connector_usage`); limitation `ORG_ACCOUNT_NOTE` ở gateway cho binding `account: org`; màn Kết nối
  có mục "Đang dùng ở", nút theo §2, hộp thoại ngắt mới.
- Khác so với bản spec:
  - Limitation ghi "Cài đặt › Kết nối" (đường dẫn thật của màn Kết nối) thay cho "Quản trị › Kết nối".
  - Máy chủ connector không truy cập được khi ngắt tài khoản org → 503 `connector_unreachable`, không đổi gì.
  - Connector chỉ Template khác dùng hiện nhãn "Template khác đang dùng" thay cho "Chưa bật".
- Test: `tests/integration/test_connectors.py` (ngắt org giữ binding và version, connector không tài khoản gỡ tool như cũ,
  run pin gặp `google_not_connected` có limitation, máy chủ tắt → 503), `test_connectors_personal.py` (ngắt user giữ
  binding, lần hai 409, tool cá nhân không có limitation org), `test_spaces.py` (`used_elsewhere` ở org gốc, space trả
  rỗng), Vitest `ConnectionsView.test.tsx`.
- Browser pass (không model thật): `/mnt/project-files/reviews/spec-092-browser-pass/README.md`.
- Chưa kiểm: tài khoản Google thật và model thật gặp `google_not_connected`.
