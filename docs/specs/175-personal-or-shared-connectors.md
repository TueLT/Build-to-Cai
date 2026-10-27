# SPEC 175 — Connector Cá nhân hoặc Dùng chung: agent dùng tài khoản của người hỏi

- Trạng thái: **Draft, đã cài trên nhánh của PR** — owner (Project Lead) đã chốt hướng trong thread "Grill me to spec
  changes" và bảo bắt đầu cài; chờ owner review PR và full suite trên laptop. Quyền đọc Drive của kết nối cá nhân (§7):
  owner chọn `drive.readonly` trên thẻ quyết định trong thread.
- Issue/PR: PR spec của thread "Grill me to spec changes" (cùng Spec 174, 176–178).
- Owner và nhóm phối hợp: BE (danh mục, gateway, connector) + FE (trang Kết nối) + connector (`tools/mcp_google`,
  `tools/connector_kit`) + Template (Template khởi đầu).
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead — duyệt hướng trong thread; văn bản chờ review PR.
- Nền: [Spec 018](018-google-connector-org-oauth.md) (tài khoản Google của org), [Spec 032](032-per-user-google-oauth.md)
  (tài khoản cá nhân, `account: user`, `X-Cai-Subject-Id`), [Spec 087](087-template-definitions-and-spaces.md) §8 (kết nối ở
  org gốc), [Spec 092](092-connector-reconnect-keeps-tools.md), [Spec 130](130-connector-standard.md),
  [Spec 131](131-google-connector-standard.md), [ADR 025](../decisions/025-google-drive-scope.md),
  [Spec 137](137-connect-card-in-conversation.md), [Spec 164](164-acting-as-the-person.md) (đồng ý theo agent).
- **Thay** [Spec 163](163-admin-assistant-org-drive.md) ở phần "trợ lý quản trị đọc Drive bằng tài khoản Google của tổ
  chức" (§6).
- Nghiên cứu: `/mnt/project-files/architecture/connections-and-knowledge-research.md` §1.

Đường dẫn code tính từ gốc repo, đối chiếu trên `main` tại `e8ee634`.

## Hiện trạng (trước spec này)

- Danh mục connector (`configs/environments/*/mcp-directory.yaml`, `backend/integrations/mcp_directory.py`) có **hai mục
  Google trên cùng một server** (`tools/mcp_google`):
  - `google-workspace` (`org_oauth: true`): một tài khoản Google của tổ chức, admin kết nối. Tool tên thường (`drive_*`,
    `sheets_*`). "Tài khoản đó thấy gì thì mọi người dùng agent có tool này thấy nấy."
  - `google-personal` (`user_oauth: true`): tài khoản riêng của từng người; tool prefix `personal_` và binding
    `account: user` (`backend/template/connectors.py`, `McpParams.account`); gateway gửi `X-Cai-Subject-Id` = initiator
    của run, kiểm đồng ý theo agent (Spec 164), không bao giờ fallback sang tài khoản org
    (`backend/integrations/mcp_gateway.py`).
- Agent nào dùng tài khoản nào do **Template** quyết (chọn tool `drive_*` hay `personal_drive_*`), không phải admin của org.
  Template khởi đầu bind cả hai họ cho trợ lý quản trị (`templates/starter/agents/admin-assistant.yaml`, Spec 163).
- Mục Meta, TikTok, Google marketing chỉ có tài khoản org (`org_oauth`); server của chúng chỉ đăng ký tool org
  (`tools/connector_kit/app.py` có cờ `personal` nhưng chưa server nào dùng).
- Owner: agent đang dùng tài khoản Google của admin/tổ chức; muốn mỗi người một kết nối để quyền dữ liệu sạch hơn.

## Cách ngành làm

| Hệ thống | Chế độ | Khi nào dùng | Nguồn |
|---|---|---|---|
| Dust | **Shared** (admin kết nối một tài khoản, "used by all users who have access to the tool") hoặc **Personal** (mỗi người tự xác thực lần đầu dùng); một chế độ mỗi tool, admin đổi được | Shared: mọi người cùng quyền, tài khoản dịch vụ. Personal: hành động gắn đúng người, quyền khác nhau theo người, audit từng người | [docs.dust.tt](https://docs.dust.tt/docs/personal-vs-workspace-credentials-for-tools-mcp-servers) |
| Microsoft Copilot Studio | Credential của người dựng agent hoặc của người dùng cuối; admin chặn được loại đầu | Credential người dựng có rủi ro "oversharing"; chặn nó thì agent chạy theo lịch thất bại vì "all agent triggers must involve an active user" | [learn.microsoft.com](https://learn.microsoft.com/en-us/microsoft-copilot-studio/configure-no-maker-authentication) |
| n8n | Fixed credential hoặc end-user credential; một workflow trộn được | End-user: mỗi người chỉ thấy dữ liệu của mình. Fixed: tài khoản chung như Slack của nhóm | [docs.n8n.io](https://docs.n8n.io/administer/manage-credentials/end-user-credentials) |
| Grok Bot Team Bots (north star) | Plugin OAuth dùng quyền người hỏi; plugin khóa/token dùng credential của Bot | Bot "acts as the person asking" | `/mnt/project-files/research/north-star/grok-bot-docs.md` |
| Claude Team/Enterprise | Connector Google: owner bật cho tổ chức, **mỗi người** tự xác thực | "Claude mirrors your existing permissions" | [support.claude.com](https://support.claude.com/en/articles/10166901) |

Điểm chung: hai chế độ, chọn theo connector. Cá nhân là chuẩn cho ứng dụng giữ tài liệu của người (Drive, Docs, Sheets,
Calendar); Dùng chung là chuẩn cho tài khoản thuộc về công ty (tài khoản quảng cáo, Page) và việc chạy không có người.

## Mục tiêu

1. Mỗi dịch vụ một connector; admin của org chọn **chế độ tài khoản**: **Cá nhân** (agent dùng tài khoản của chính người
   hỏi, nhà cung cấp quyết người đó mở được gì) hoặc **Dùng chung** (một tài khoản của tổ chức do admin kết nối).
2. Mặc định: Google Drive, Docs, Sheets, Calendar là Cá nhân; Google Ads, Analytics, YouTube, Search Console, Meta, TikTok là
   Dùng chung.
3. Hai mục Google hiện nay gộp thành một ("Google Workspace"); Template bind tool một lần, chế độ của org quyết tài khoản.
4. Org đang dùng tài khoản Google của tổ chức giữ Dùng chung cho tới khi admin đổi; không gì hỏng khi cập nhật.

## Ngoài phạm vi

- Chế độ theo từng tool hay từng agent (một chế độ cho cả connector, như Dust).
- Chế độ Cá nhân cho Meta, TikTok, Google marketing: server của chúng chưa có tool cá nhân; thêm sau bằng cờ ở danh mục và
  đăng ký tool `personal` trong kit, không đổi thiết kế này.
- Domain-wide delegation, service account cho chế độ Cá nhân.
- Xác minh ứng dụng Google (verification, CASA): việc của owner, đã nằm trong khoảng trống production.

## Thiết kế

```mermaid
flowchart TD
  call["Agent gọi tool của connector có tài khoản"] --> legacy{"Binding cũ account: user?"}
  legacy -->|"có"| personal["Chế độ Cá nhân"]
  legacy -->|"không"| mode{"Chế độ của org gốc cho connector"}
  modes[("org_connector_modes, RLS")] --> mode
  mode -->|"Cá nhân"| personal
  mode -->|"Dùng chung"| shared["Chế độ Dùng chung"]
  personal --> subj["Subject = initiator của run, thiếu thì từ chối"]
  subj --> consent["Đồng ý theo agent (Spec 164)"]
  consent --> srvp["Server: X-Cai-Account-Mode personal + X-Cai-Subject-Id"]
  shared --> srvs["Server: X-Cai-Account-Mode shared, tài khoản org"]
```

### §1 Danh mục

- Giữ hai cờ có sẵn làm "chế độ được hỗ trợ": `user_oauth: true` = có Cá nhân, `org_oauth: true` = có Dùng chung.
- Thêm `default_account_mode: personal | shared`, bắt buộc khi mục có cả hai cờ; mục chỉ một cờ thì chế độ là cờ đó.
  `parse_directory` từ chối mục thiếu hoặc sai.
- `google-workspace` (đổi tên hiển thị "Google Workspace"): `org_oauth: true`, `user_oauth: true`,
  `default_account_mode: personal`, `picker: true`; mô tả viết lại theo hai chế độ.
- `google-personal` giữ trong file với `listed: false` (cờ mới): không hiện ở trang Kết nối, không bật được, chỉ để binding
  cũ của các Template version đã ghim (`server_ref: directory:google-personal`, tool `personal_*`) chạy tiếp như Cá nhân.
- Meta, TikTok, Google marketing không đổi (chỉ `org_oauth`, nên luôn Dùng chung).
- Sửa cả ba file `configs/environments/{local,railway,aws}/mcp-directory.yaml`.

### §2 Chế độ của org

- Bảng `org_connector_modes` (RLS theo org, `enable_org_rls`): `org_id`, `connector_id`, `mode` (`personal` | `shared`),
  `version`, `updated_by`, `updated_at`; khóa (`org_id`, `connector_id`).
- Chế độ thuộc **org gốc** (cùng chỗ với tài khoản, Spec 087 §8); space dùng chế độ của org gốc, không đặt riêng.
- Không có dòng → `default_account_mode` của danh mục.
- Migration: mỗi org gốc đang có ghi một dòng `('google-workspace', 'shared')`, giữ đúng hành vi hiện nay (tool tên thường
  dùng tài khoản org). Org tạo sau migration không có dòng nên theo mặc định Cá nhân.

### §3 Gateway (`backend/integrations/mcp_gateway.py`)

Trước bước subject hiện nay:

1. Chế độ hiệu lực: binding `account: user` (cũ) → Cá nhân; còn lại, mục có tài khoản → chế độ của org gốc (§2); mục không
   có tài khoản → không có chế độ (như cũ).
2. Cá nhân: như binding `account: user` hôm nay: subject = initiator của run (thiếu → `subject_missing`, không gọi), kiểm đồng
   ý theo agent (Spec 164 §2), không bao giờ dùng tài khoản org.
3. Dùng chung: không gửi subject, không hỏi đồng ý (như tool org hôm nay).
4. Gửi header `X-Cai-Account-Mode: personal | shared` cho mọi lời gọi tới mục có tài khoản; audit `tool_call` ghi thêm
   `account_mode`.
5. Đọc chế độ mỗi lời gọi (như trạng thái tài khoản), không ghim theo run. Effect `kind: tool` ghi `account_mode` (và subject)
   lúc đề xuất; lúc thực thi chế độ đã đổi → effect `failed` mã `account_mode_changed`, không gọi server, agent đề xuất lại.

### §4 Server connector

- `tools/connector_kit/app.py` (`call_context`) và `tools/mcp_google/server.py`: tool tên thường đọc `X-Cai-Account-Mode`.
  `personal` → bắt buộc `X-Cai-Subject-Id` và dùng tài khoản của subject (thiếu → `subject_missing`, chưa kết nối →
  `user_account_not_connected`), không fallback tài khoản org. `shared` hoặc thiếu header (cAI cũ) → tài khoản org như hôm nay.
- Tool `personal_*` giữ làm bí danh của tool tên thường ở chế độ `personal`, cho Template version cũ; tool mới không thêm
  bí danh.
- Token cá nhân vẫn lưu theo (org, subject) như Spec 032; đổi chế độ không xóa token nào.

### §5 API và trang Kết nối

| Route | Quyền | Ghi chú |
|---|---|---|
| `GET /api/v1/connectors` | như cũ | Mỗi mục thêm `account_modes` (chế độ hỗ trợ), `account_mode` (hiệu lực), `account_mode_version`; mục `listed: false` không trả |
| `PUT /api/v1/connectors/{connector_id}/account-mode` | `connector.manage` (org gốc) | `{mode, expected_version}`; Idempotency-Key; lệch version → 409; chế độ không hỗ trợ → 422 `account_mode_unsupported`; audit `connector.account_mode_changed` (cũ → mới) |
| `POST /api/v1/connectors/{connector_id}/enable` | như cũ | Chế độ Cá nhân không cần tài khoản org đã kết nối (bỏ 409 `connector_account_not_connected` cho trường hợp này) |
| `GET /api/v1/connectors/my` | như cũ | Liệt kê mục có chế độ hiệu lực Cá nhân (thay cho "mục `user_oauth`") |

Trang Kết nối của admin, mục có hai chế độ:

- Dòng "Agent dùng tài khoản nào": **Của từng người** (mặc định, kèm câu "Mỗi người kết nối tài khoản của chính mình; agent
  chỉ thấy những gì người hỏi thấy") hoặc **Dùng chung của tổ chức** (kèm câu "Mọi người dùng agent có tool này thấy và làm
  được những gì tài khoản <email> làm được").
- Đổi chế độ → hộp xác nhận nói hệ quả; tài khoản không bị ngắt.
- Cá nhân: hiện "N người đã kết nối" (đếm từ `linked_subjects`); tài khoản org còn kết nối hiện ở dòng "Tài khoản của tổ
  chức (không dùng ở chế độ Của từng người)" với nút Ngắt kết nối.
- Dùng chung: phần tài khoản org như hôm nay (kết nối, mặc định, chọn file, ngắt).

Cài đặt › Kết nối của từng người: mục ở chế độ Dùng chung có tài khoản cá nhân cũ thì hiện "Tổ chức đang dùng tài khoản
chung; tài khoản của bạn không được dùng" kèm nút Ngắt kết nối.

### §6 Template khởi đầu (thay phần Drive của Spec 163)

- `templates/starter/tools.yaml`: bỏ binding `personal_drive_*`; giữ `drive_search`, `drive_list`, `drive_read`,
  `drive_export_text`, `drive_create_file` trên `directory:google-workspace`, không có `account`.
- `templates/starter/agents/admin-assistant.yaml`: bỏ `personal_drive_*`; instructions và skill nói "Drive dùng tài khoản theo
  chế độ của tổ chức: Của từng người là Drive của chính admin". Skill `using-org-drive` đổi thành `using-google-drive`
  (Spec 176 viết lại phần kho tri thức).
- Validator Template: binding mới trỏ `directory:google-personal` → 422 `connector_not_listed` (chỉ version cũ đã ghim chạy
  tiếp).

### §7 Quyền đọc Drive của kết nối cá nhân

ADR 025 đặt hồ sơ `picked` (`drive.file` + Google Picker) làm mặc định khi có khóa Picker. Với kết nối cá nhân, hồ sơ đó
chỉ thấy file chính người đó đã chọn cho cAI, và Google không ghi rõ chọn thư mục có mở được file có sẵn trong đó không
(ADR 025). Bản đồ tài liệu của Spec 176 trỏ tới thư mục của công ty sẽ trống với mọi người chưa tự chọn.

Owner chọn (thẻ quyết định trong thread): **kết nối cá nhân xin hồ sơ `full` (`drive.readonly`)**, không phụ thuộc khóa
Picker; kết nối của tổ chức giữ mặc định ADR 025; `CAI_GOOGLE_DRIVE_SCOPE=picked` của server vẫn ép hồ sơ `picked` cho mọi
kết nối. Hệ quả: `drive.readonly` là scope "restricted": khi ứng dụng chưa xác minh, mỗi người thấy màn "ứng dụng chưa được
xác minh" một lần và tối đa 100 người dùng; mở rộng cần Google verification và đánh giá bảo mật CASA hằng năm.
ADR 025 thêm ghi chú: kết nối cá nhân dùng hồ sơ `full` theo Spec 175 §7.

## Quyết định

1. **Hai chế độ, một chế độ mỗi connector, admin của org gốc chọn** (owner, theo Dust). Space dùng chế độ của org gốc.
2. **Mặc định Cá nhân cho Google Workspace, Dùng chung cho tài khoản quảng cáo và mạng xã hội** (owner).
3. **Gộp hai mục Google**; `google-personal` thành mục ẩn để Template version cũ chạy tiếp.
4. **Chế độ đi tới server bằng header `X-Cai-Account-Mode`**, cùng tool; không đổi tên tool theo chế độ (tên tool đổi thì
   manifest đã ghim lệch).
5. **Org hiện có giữ Dùng chung** cho tới khi admin đổi (migration ghi dòng); org mới theo mặc định.
6. **Đổi chế độ không ngắt tài khoản, không xóa đồng ý**; effect đã đề xuất ở chế độ cũ không chạy ở chế độ mới.
7. **Routine:** Cá nhân dùng tài khoản của người tạo routine với đồng ý "luôn" (Spec 164 §6); Dùng chung dùng tài khoản org.
8. Sản phẩm khả dụng trước: không có chế độ theo tool, không có chính sách bắt buộc Cá nhân cho cả deployment (thêm sau bằng
   cờ danh mục, không đổi bảng).
9. **Kết nối cá nhân xin `drive.readonly`** (owner, thẻ quyết định): bản đồ tri thức (Spec 176) đọc được thư mục công ty mà
   người hỏi có quyền, không cần mỗi người tự chọn thư mục.

## Tiêu chí chấp nhận

1. Org mới: trang Kết nối hiện Google Workspace ở chế độ Của từng người; agent gọi `drive_search` → server nhận
   `X-Cai-Account-Mode: personal` + subject của người hỏi; người chưa kết nối → thẻ Kết nối; chưa cho phép agent → thẻ Cho
   phép (Spec 164).
2. Hai người khác quyền trên Drive hỏi cùng agent cùng câu → mỗi người chỉ nhận file tài khoản của mình mở được.
3. Admin đổi sang Dùng chung, xác nhận → lời gọi sau dùng tài khoản org, không hỏi đồng ý; audit `connector.account_mode_changed`.
4. Org có trước spec: sau migration ở Dùng chung, agent chạy như trước; Template version cũ dùng `personal_*` vẫn chạy bằng
   tài khoản cá nhân.
5. Effect ghi Sheets đề xuất ở Dùng chung, admin đổi sang Cá nhân rồi mới duyệt → effect `failed` `account_mode_changed`,
   server không được gọi.
6. Meta, TikTok, Google marketing không có lựa chọn chế độ; `PUT .../account-mode` với `personal` → 422.
7. Người không có `connector.manage` đổi chế độ → 403; space không đổi được chế độ (403/404 theo quy ước hiện có).

## Test

- Unit: `parse_directory` (cờ, mặc định, `listed`); gateway chọn chế độ (binding cũ, dòng của org, mặc định), header, audit,
  effect lệch chế độ (`backend/tests/unit/test_mcp_subject_account.py`); kit đọc header (`tools/connector_kit` tests);
  `tools/mcp_google` tool tên thường ở hai chế độ, bí danh `personal_*`.
- DB: `backend/tests/integration/test_connector_account_modes.py`: route đổi chế độ (quyền, idempotency, version, audit),
  migration ghi dòng cho org có sẵn, space đọc chế độ org gốc, `/connectors/my`.
- Web: trang Kết nối (lựa chọn chế độ, hộp xác nhận, "N người đã kết nối"), Cài đặt › Kết nối khi Dùng chung.
- E2E: `tests/e2e/connections.spec.ts` thêm đổi chế độ; `tests/e2e/connect-card.spec.ts` và `consent-card.spec.ts` chạy ở chế
  độ Cá nhân của org mới.

## Việc của owner

- Thêm scope `drive.readonly` vào màn đồng ý OAuth của project Google Cloud (Data access) trước khi bật bản này; chấp nhận màn
  "chưa xác minh" và trần 100 người cho tới khi xác minh (§7).

## Ghi chú khi cài

Chỗ bản cài khác hoặc chi tiết hơn thiết kế ở trên:

- Migration `0101_org_connector_modes`: bảng `org_connector_modes` (RLS, CHECK `mode`), cột `audit_events.account_mode` và
  `proposals.account_mode` thêm bằng `ADD COLUMN IF NOT EXISTS` (migration 0006 dựng `audit_events` từ metadata hiện hành,
  như 0034). Dòng `shared` cho org gốc có sẵn ghi `updated_by = 'system:migration-0101'`; space không có dòng.
- Đọc chế độ: `persistence/connector_modes.py` (`mode_reader`), gateway gọi mỗi lời gọi tool; `DirectoryEntry.mode_for`
  chọn dòng của org hoặc `default_account_mode`.
- `proposals.account_mode` không nằm trong digest của proposal (chỉ là trạng thái lúc đề xuất). Mã lỗi `account_mode_changed`
  thêm vào `ToolCallError.code`.
- Space (§5 tiêu chí 7): danh sách trả `account_mode_editable: false` (radio chỉ đọc kèm "Chế độ do tổ chức gốc chọn."), `PUT`
  từ space → 403 `account_mode_root_only`.
- Bật/tắt theo chế độ: mục hai chế độ dùng tool tên thường (`_personal_family` chỉ đúng với mục chỉ có `user_oauth`, như
  `google-personal` cũ, nên họ `personal_*` chỉ thuộc mục đó). Tắt ở chế độ Của từng người thu hồi tài khoản cá nhân của mọi
  người (Spec 032 Q8); Dùng chung như tài khoản của tổ chức.
- Mục `listed: false`: không trả ở danh sách và `/connectors/my`, xem trước/bật/đổi chế độ → 404. Validator chỉ kiểm lúc đọc
  định nghĩa từ file (`template/discovery.py`, seed/validate); version đã ghim trong DB chạy tiếp.
- `/connectors/my` ở chế độ Dùng chung: mục chỉ còn khi người gọi có tài khoản cá nhân cũ, thẻ chỉ có tên tài khoản, nút Ngắt
  kết nối và câu "Tổ chức đang dùng tài khoản chung…" (không Kết nối, không tool).
- Dòng "Tài khoản của tổ chức (không dùng ở chế độ Của từng người)" ngắt bằng route ngắt từng tài khoản sẵn có (`DELETE`
  theo `account_id`), không thêm route.
- Server Google: kết nối cá nhân lấy hồ sơ `full` trừ khi `CAI_GOOGLE_DRIVE_SCOPE=picked` (`google_accounts.py`); header
  `X-Cai-Account-Mode` sai giá trị → 400 `invalid_account_mode`.
- Skill `using-org-drive` đổi thành `using-google-drive`; `setting-up-org` và `building-knowledge-maps` trỏ skill mới.
- E2E: org mẫu không có dòng chế độ nên Google ở Của từng người; mỗi spec Google đặt chế độ mình cần bằng `setAccountMode`
  (`tests/e2e/support/workspace.ts`) vì DB E2E dùng chung giữa các spec. `admin-drive.spec.ts` đổi org mới sang Dùng chung
  trên trang Kết nối để đi đường tài khoản của tổ chức.

## Hạn chế

- Ở chế độ Cá nhân, agent chỉ đọc được tài liệu công ty khi người hỏi có quyền trên Google; owner phải chia sẻ thư mục cho
  tài khoản Google của từng người (hoặc nhóm) ngay trong Google.
- Org có cả binding cũ `google-personal` và binding mới có thể hỏi đồng ý hai lần (đồng ý theo `connector_id`).
- Nhà cung cấp chỉ thấy người dùng, không thấy agent (như Spec 164).
