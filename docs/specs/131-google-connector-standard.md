# SPEC 131 — Connector Google theo chuẩn connector (connector kit) và scope Drive

- Trạng thái: **Approved** — quyết định theo ủy quyền thường trực của owner ngày 21/10/2026 ("Approve everything for me
  while executing the plan"; decided under the owner's standing approval of 21/10). Không có Q&A riêng: owner yêu cầu
  các thread tự quyết và ghi lại quyết định.
- Issue/PR: phần 1 — PR "Google trên connector kit" (bước 6); phần 2 — PR "Google Picker" (bước 6)
- Owner và nhóm phối hợp: BE (MCP server Google, connector kit), FE (trang Kết nối), bước 7 (Spec 163/164/047 dùng thư
  mục Drive đã chọn)
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead, ủy quyền 21/10/2026
- Quyết định nền: [Spec 130](130-connector-standard.md) và [ADR 024](../decisions/024-connector-standard.md) (chuẩn
  connector); [ADR 025](../decisions/025-google-drive-scope.md) (scope Drive); [Spec 018](018-google-connector-org-oauth.md)
  (OAuth của org); [Spec 023](023-google-workspace-write-tools.md) (tool ghi); [Spec 032](032-per-user-google-oauth.md)
  (tài khoản cá nhân); [Spec 057](057-google-sign-in-and-meetings.md) (`login_hint`, lịch); [Spec 092](092-connector-reconnect-keeps-tools.md);
  [Spec 137](137-connect-card-in-conversation.md) (thẻ Kết nối).
- Kế hoạch: `/mnt/project-files/plans/cai-production-plan.md` bước 6; north star AP-2, AP-3 (J2).

## Bối cảnh

Connector Google (`tools/mcp_google`) có trước chuẩn connector: một tài khoản mỗi org (và mỗi người, Spec 032), kho
token file riêng (`oauth.py`, `EncryptedFileTokenStore`), state OAuth trong bộ nhớ một process, sổ chống trùng trong bộ
nhớ, mã lỗi riêng (`google_not_connected`, `google_reauth_required`, `user_account_not_connected`), và gọi Google bằng
`urllib` không có backoff chung. Spec 130 định nghĩa chuẩn cho mọi connector (nhiều tài khoản có nhãn, kho token
Secrets Manager, state niêm phong dùng chung giữa replica, sức khỏe từng tài khoản, mã lỗi chung, retry/backoff, sổ
chống trùng PostgreSQL, test hợp đồng và smoke). Hạ tầng AWS (bước 2) chạy Google như mọi connector khác
(`mcp-google` :8766, Secrets Manager `<env>/mcp/google`), nên Google phải theo chuẩn trước khi lên AWS.

Song song, scope `drive.readonly` là scope *restricted*: app public phải qua đánh giá CASA hằng năm. ADR 025 quyết
định `drive.file` + Google Picker là mặc định, `drive.readonly` sau cờ deployment.

Thực tiễn ngành (đã dẫn ở ADR 024/025): Google khuyên `drive.file` cho đa số app
([scope Drive](https://developers.google.com/workspace/drive/api/guides/api-specific-auth)); Picker là cách chuẩn để người
dùng cấp quyền theo file ([Picker](https://developers.google.com/workspace/drive/picker/guides/overview)); token trong
trình duyệt lấy bằng Google Identity Services
([token model](https://developers.google.com/identity/oauth2/web/guides/use-token-model)); Grok, ChatGPT, Claude kết nối
nhiều tài khoản Google có nhãn và báo "cần kết nối lại" theo từng tài khoản.

## Mục tiêu

1. Server Google chạy trên `tools/connector_kit`: tài khoản, OAuth, kho token, state, sức khỏe, giao thức quản trị v2,
   sổ chống trùng, retry/backoff là code của kit; tool, dữ liệu fake, giới hạn thư mục giữ nguyên hành vi.
2. Nhiều tài khoản Google có nhãn mỗi org và mỗi người; model chọn bằng đối số `account`, xem danh sách bằng tool.
3. Mã lỗi chung Spec 130 §4; platform, thẻ Kết nối, thẻ họp và corpus vẫn hiểu đúng.
4. Nâng cấp không mất kết nối: kho token cũ được nhập một lần.
5. Hồ sơ scope theo ADR 025 (`full` | `picked`) và (phần 2) trang chọn file Google Picker.
6. Test hợp đồng trên cassette và smoke plan sống (D5) cho Google.

## Ngoài phạm vi

- Google Ads, GA4, YouTube, Search Console (Spec 134, server `mcp-google-marketing`).
- Đơn xác minh OAuth với Google, app Internal, CASA: owner action (bước 6, round 2).
- Thay `FakeBackend` (dữ liệu tổng hợp Drive/Sheets/Calendar) bằng simulator HTTP: fake giữ backend dữ liệu riêng; hợp
  đồng HTTP với Google được kiểm bằng cassette (§6).
- Đổi tên mã `google_*` trong trạng thái corpus (`spaces`, `admin`): giữ nguyên, chỉ thêm alias (§3).

## Phạm vi file/module

- `tools/mcp_google/google_accounts.py` (mới): product `google`, `GoogleOAuthProvider`, `KitOpener`, hồ sơ scope,
  `GoogleOAuthSim`, `import_legacy_store`.
- `tools/mcp_google/server.py`: `KitWorkspace`/`FakeWorkspace`, `build_connector` trên `ConnectorApp`, tool liệt kê tài
  khoản; `tools/mcp_google/oauth.py` gỡ.
- `tools/mcp_google/google_backend.py`: mã lỗi Spec 130 §4.
- `tools/mcp_google/smoke.py`, `tools/connectors_smoke.py`, `npm run connectors:smoke`; `tools/mcp_google/cassettes/`.
- `tools/connector_kit`: `AccountManager.forget_access`, `clear_access_cache`; cassette lọc `token`, `<redacted>` khớp mọi
  giá trị; màn đồng ý giả theo `login_hint`.
- `backend/knowledge/drive_corpus.py` (alias mã), `apps/web/src/components/workspace/MeetingEffectCard.tsx` (mã mới).
- Phần 2: trang Picker của server, route platform lấy link Picker, nút FE "Chọn file cho cAI".

## Thiết kế

```mermaid
flowchart LR
  subgraph cai["cAI (API + worker)"]
    gw["Gateway MCP<br/>X-Cai-Org-Id, X-Cai-Subject-Id"]
    adm["mcp_account<br/>client quản trị v2"]
  end
  subgraph srv["MCP server Google"]
    guard["BearerGuard<br/>bearer chia sẻ, header"]
    tools["Tool Drive / Sheets / Calendar<br/>+ google_list_accounts"]
    mgr["AccountManager<br/>tài khoản, sức khỏe"]
    vault[("Vault<br/>file / Secrets Manager")]
    ledger[("Ledger<br/>bộ nhớ / PostgreSQL")]
    http["KitOpener → ProviderClient<br/>retry, backoff"]
    cb["/oauth/callback<br/>state niêm phong"]
  end
  google["Google OAuth + API"]
  browser["Trình duyệt admin / người dùng"]
  gw -->|tool call| guard --> tools
  adm -->|/admin/*| guard
  tools --> mgr --> vault
  tools --> ledger
  tools --> http --> google
  mgr -->|refresh, revoke| google
  browser -->|đồng ý| google -->|code| cb --> mgr
```

### §1 Product và tài khoản

- Một product `google` cho cả hai connector id của danh mục (`google-workspace` của org, `google-personal` cá
  nhân); tài khoản org theo `X-Cai-Org-Id`, tài khoản cá nhân theo thêm `X-Cai-Subject-Id` (Spec 032). Họ `personal_*`
  không bao giờ dùng tài khoản org.
- Nhiều tài khoản mỗi (org, subject), nhãn = email Google; tài khoản đầu là mặc định. Mọi tool nhận `account` tùy chọn
  (account_id, email không phân biệt hoa thường); kết quả có `account: {account_id, label}`. Tool
  `google_list_accounts` / `personal_google_list_accounts` (chỉ đọc) trả `account_id`, `label`, `default`, `health`,
  `write_access`.
- Spec 057: `start` nhận `expected_email` (→ `login_hint`; tài khoản khác → thu hồi, `account_mismatch`) và
  `return_path`. Kết nối lại một tài khoản (`account_id`) gửi email của nó làm `login_hint`.

### §2 OAuth và kho token

- `GoogleOAuthProvider` trên `StandardOAuth2Provider` của kit: PKCE S256, `access_type=offline`, `prompt=consent`,
  scope đọc bắt buộc + ghi (người dùng bỏ chọn được) + `openid email`. Thiếu scope đọc hoặc không có email trong
  `id_token` → thu hồi ngay, không lưu (`insufficient_scope`, `no_email`). `spreadsheets` thay được
  `spreadsheets.readonly` khi kiểm đọc.
- Kho token: vault của kit (`CAI_CONNECTOR_VAULT`); file mặc định `.local/mcp_google/accounts.enc`
  (`CAI_GOOGLE_MCP_ACCOUNTS_FILE`, khóa `CAI_GOOGLE_MCP_STORE_KEY`); production `aws` (mỗi tài khoản một secret).
- Nâng cấp: có file cũ `CAI_GOOGLE_MCP_STORE_FILE` (mặc định `.local/mcp_google/tokens.enc`) → mỗi bản ghi org/người
  thành một tài khoản của kit (giữ email, scope, refresh token, trạng thái reauth) rồi file cũ đổi tên `.imported`.
  Khóa sai hoặc file hỏng → server không khởi động (như trước).
- State OAuth: `StateSealer` (`CAI_CONNECTOR_STATE_KEY`), dùng một lần, 10 phút.
- 401 của Google API → bỏ access token đã cache của đúng tài khoản (`forget_access`); lần sau làm mới, `invalid_grant`
  → tài khoản `reauth_required` (giữ nhãn, bỏ credential).

### §3 Mã lỗi

| Mã cũ | Mã mới (Spec 130 §4) |
| --- | --- |
| `google_not_connected`, `user_account_not_connected` | `account_not_connected` |
| `google_reauth_required` | `account_reauth_required` |
| `google_error` | `provider_error` |
| lỗi mạng | `provider_unavailable` |
| — | `account_not_found` (kèm danh sách tài khoản) |

Gateway (Spec 092 `ORG_ACCOUNT_NOTE`, Spec 137 `connection_needed`) đã nhận cả hai họ. Corpus Drive đổi mã mới về mã
cũ (`ACCOUNT_CODE_ALIASES`) để trạng thái lần nạp, tự nạp lại khi kết nối (`corpus_autoload`) và gợi ý admin giữ
nguyên. Thẻ họp (`MeetingEffectCard`) hiện chữ cho mã mới.

### §4 Hồ sơ scope (ADR 025)

`CAI_GOOGLE_DRIVE_SCOPE`:

- `full`: đọc `drive.readonly`, `spreadsheets.readonly`, `calendar.readonly`; ghi `spreadsheets`, `drive.file`,
  `calendar.events`.
- `picked`: đọc `drive.file`, `spreadsheets.readonly`, `calendar.readonly`; ghi `spreadsheets`, `calendar.events`.

Phần 1 giữ mặc định `full` (hành vi hiện tại, chưa có cách chọn file). Phần 2: không đặt `CAI_GOOGLE_DRIVE_SCOPE` thì
mặc định là `picked` khi server chạy OAuth thật và có đủ `CAI_GOOGLE_PICKER_API_KEY` + `CAI_GOOGLE_PICKER_APP_ID`, còn
lại `full` (không có cách chọn file thì `drive.file` không đọc được gì). Đặt biến thì giá trị đặt luôn thắng. Chỉ một
trong hai khóa Picker, hoặc sai dạng, thì server dừng khởi động (cấu hình sai, không âm thầm tắt Picker). Tài khoản kết
nối trước giữ scope đã cấp cho tới khi kết nối lại. Chế độ fake chọn hồ sơ bằng biến như trước (E2E chạy `full`).

### §5 Google Picker (phần 2)

```mermaid
sequenceDiagram
    participant B as Trình duyệt
    participant W as Web cAI
    participant P as API cAI
    participant S as Server Google
    participant G as Google
    B->>W: bấm Chọn file cho cAI
    W->>P: POST picker-link
    P->>S: POST /admin/picker/start (bearer)
    S-->>P: picker_url có state niêm phong
    P-->>W: picker_url, expires_in
    W->>B: mở cửa sổ con picker_url
    B->>S: GET /oauth/google/picker?state=
    B->>G: GIS token client drive.file (token ở trình duyệt)
    B->>G: Google Picker, chọn file và thư mục
    B->>S: POST /oauth/google/picker/picked (state, id)
    S->>G: files.get, liệt kê thư mục bằng token của server
    S-->>B: return_url ?picker=picked&count=n
    B->>W: trang Kết nối ở cửa sổ con gửi postMessage rồi đóng
    W->>P: tải lại tài khoản và tài sản
```

- Danh mục: mục khai `picker: true` (chỉ hợp lệ cùng `org_oauth` hoặc `user_oauth`) thì listing (`GET /connectors`,
  `GET /connectors/my`) trả `picker: true` và FE hiện nút. Danh mục local, AWS và E2E khai cho `google-workspace` và
  `google-personal`.
- Route platform `POST /connectors/{id}/accounts/{account_id}/picker-link` (`connector.manage`) và
  `POST /connectors/my/{id}/accounts/{account_id}/picker-link` (chính chủ, subject = principal của người gọi) → URL
  trang Picker của server, kèm state niêm phong của kit (`purpose: picker`, org, subject, account, email, hạn 10 phút,
  dùng một lần; callback OAuth không nhận state này). Mục không khai `picker` → 422 `connector_picker_unsupported`; tài
  khoản không có → 404; tài khoản cần đăng nhập lại → 409 `connector_account_not_connected`; server chưa có khóa Picker
  → 409 `connector_picker_not_configured`. Dòng `route_authorization.py`, audit `connector.picker_opened` (resource =
  tài khoản, reason = connector). `GET /connectors/my/{id}/assets` cho người dùng xem file đã chọn của chính mình.
- Trang `/oauth/google/picker` của server: Google Identity Services token client (`drive.file`, `login_hint` = email tài
  khoản) lấy access token **trong trình duyệt**; Picker (API key giới hạn referrer, app id = số project) cho chọn nhiều
  file và thư mục, kể cả Drive dùng chung; kết quả gửi về server (`POST /oauth/google/picker/picked` với state). Token
  của server không xuống trình duyệt; token của trình duyệt không lên server. CSP có nonce cho script và chỉ mở
  các origin Google mà GIS và Picker cần.
- Server kiểm từng mục bằng token **của server** (`files.get`): mục tài khoản không đọc được bị bỏ qua (ví dụ chọn bằng
  tài khoản Google khác) và được đếm vào `skipped`. Mục đã chọn lưu vào bản ghi tài khoản (`picked`, tối đa 500, mới
  nhất trước, chọn lại không nhân đôi) và thành tài sản của tài khoản (`/admin/assets`, `kind: drive_file |
  drive_folder`, `url` mở ở Google Drive). Thư mục: thử liệt kê con → `contents: listed` hoặc `picked_only`.
- FE: nút **Chọn file cho cAI** trên dòng tài khoản (chi tiết connector của admin, thẻ cá nhân) mở cửa sổ con
  (`connectWindow.ts`, rộng hơn cửa sổ đăng nhập); trang Kết nối trong cửa sổ con gửi kết quả về rồi tự đóng; trang mẹ
  báo số mục đã thêm (hoặc số mục bỏ qua), tải lại danh sách và mở sẵn danh sách mục đã chọn. Trình duyệt chặn cửa sổ
  con → chọn trong tab hiện tại, quay về trang Kết nối kèm kết quả. Tài khoản chưa có file: nút là nút chính, dòng ghi
  "Chưa chọn file nào cho cAI.". Danh sách cá nhân dùng bản đệm (stale-while-revalidate) nên tải lại không thay mục bằng
  "đang tải".
- Fake: trang Picker giả liệt kê file của fixture (form, không JavaScript; CSP `form-action` cho phép origin trang Kết
  nối vì trình duyệt áp `form-action` cho cả chuyển hướng 303). Hồ sơ `picked` ở chế độ fake: `PickedView` cho
  FakeBackend nhìn như `drive.file` (chỉ thấy mục đã chọn, con của thư mục đã chọn và file cAI tạo).

### §6 Test

- Đơn vị (`test_mcp_google_oauth.py`, `test_mcp_google_write.py`, `test_mcp_google.py`, `test_mcp_google_personal.py`):
  luồng fake của kit, nhiều tài khoản, `account`, `account_not_found`, đổi mặc định, ngắt một, `invalid_grant`, kết nối
  lại đúng danh tính, `forget-org`, bearer, service account, adapter thật trên transport giả (URL đồng ý theo hồ sơ,
  scope, thiếu scope/email → thu hồi, refresh), `login_hint`, nhập kho cũ, sổ chống trùng.
- Hợp đồng (`test_mcp_google_contract.py`): cassette `tools/mcp_google/cassettes/workspace.json` (hình dạng theo tài liệu
  Google, giá trị tổng hợp) cho đổi code, Drive `files.list`, Docs export, Sheets `values.get`/`append` (RAW), Calendar
  `events.list`/`insert` (Meet, `sendUpdates`), thu hồi; 403 `userRateLimitExceeded` thử lại rồi thành công; 401 → làm
  mới → `invalid_grant` → `reauth_required`; 5xx thử lại rồi `provider_unavailable`. Round 2 ghi lại cassette bằng
  `RecordingTransport` trên tài khoản canary.
- Smoke (`tools/mcp_google/smoke.py`): liệt kê tài khoản, tìm Drive, tạo rồi xóa một sự kiện không mời ai trên lịch
  chính; xanh trên fake, đỏ `account_not_connected` khi org chưa kết nối.
- Tích hợp (PostgreSQL): `test_connectors.py`, `test_connectors_personal.py`, `test_google_write_effect.py`,
  `test_meeting_flow.py`, `test_drive_corpus_and_sheet_preview.py`, `test_google_signin_calendar_chain.py`,
  `test_create_org.py`.
- Trình duyệt: `tests/e2e/connections.spec.ts` (`@goal:J2`), `tests/e2e/connect-card.spec.ts` (`@ns:AP-4`).
- Phần 2: đơn vị `test_mcp_google_picker.py` (link cần bearer và tài khoản đã kết nối, trang giả và CSP, lưu file và
  thư mục, state dùng một lần và không lẫn giữa org, tài khoản ngắt hoặc cần đăng nhập lại, tài khoản cá nhân theo
  subject, `PickedView`, trang thật có nonce và không lộ token server, thiếu khóa, mặc định hồ sơ); kit
  (`test_connector_kit.py`: `purpose` của state, `ttl_seconds`); tích hợp `test_connector_picker.py` (admin, lỗi,
  thành viên); web `ConnectionsView.test.tsx` (cửa sổ con và thông báo, tài sản cá nhân có link an toàn, quay về cùng
  tab, admin chưa bật); trình duyệt `tests/e2e/connections-picker.spec.ts` (`@goal:J2 @ns:AP-1 @ns:AP-2`).

### §7 Biến môi trường

| Biến | Ý nghĩa |
| --- | --- |
| `CAI_GOOGLE_MCP_ACCOUNTS_FILE` | Kho token dạng file của kit (mặc định `.local/mcp_google/accounts.enc`) |
| `CAI_GOOGLE_MCP_STORE_KEY` | Khóa Fernet của kho file (giữ tên cũ để không phải tạo khóa mới) |
| `CAI_GOOGLE_MCP_STORE_FILE` | File token cũ, chỉ để nhập một lần |
| `CAI_GOOGLE_DRIVE_SCOPE` | `full` \| `picked` (§4) |
| `CAI_CONNECTOR_VAULT`, `CAI_CONNECTOR_STATE_KEY`, `CAI_CONNECTOR_LEDGER_DSN`, `CAI_MCP_ALLOWED_HOSTS` | Như Spec 130 §11 |
| Phần 2: `CAI_GOOGLE_PICKER_API_KEY`, `CAI_GOOGLE_PICKER_APP_ID` | API key Picker (giới hạn HTTP referrer theo origin server Google, chỉ Picker API) và số project Google Cloud; có đủ cả hai thì mặc định hồ sơ `picked` (§4) |

## Dependency và contract

- Không thêm dependency. Kit có sẵn từ Spec 130.
- Contract với cAI: giao thức quản trị v2 của kit (Spec 130 §8); platform đã nói v2 từ PR nền tảng Spec 130. Tool
  giữ tên và đối số, thêm `account` tùy chọn (không phải drift, Spec 130 §9.5) và hai tool liệt kê tài khoản.
- Mã lỗi đổi theo §3; ai đọc mã `google_*` từ kết quả tool cần nhận thêm mã mới (đã sửa trong repo).
- Danh mục AWS (`configs/environments/aws/mcp-directory.yaml`) và Terraform (`mcp-google` :8766, `/oauth/callback`,
  `/oauth/google/*`) đã khớp.

## Acceptance criteria

1. Org nối hai tài khoản Google: cả hai liệt kê được (`/admin/accounts`, `google_list_accounts`), tài khoản đầu mặc
   định, tool chọn được theo email hoặc id, sai → `account_not_found` kèm danh sách; đổi mặc định và ngắt một tài khoản
   có hiệu lực ngay.
2. Tài khoản chỉ cấp quyền đọc: tool đọc chạy, tool ghi `insufficient_scope`.
3. Google thu hồi quyền: lời gọi sau `account_reauth_required`, tài khoản `reauth_required`; kết nối lại bằng tài khoản
   khác bị từ chối (`account_mismatch`), đúng tài khoản thì chạy lại.
4. Org khác không thấy tài khoản; `forget-org` xóa và thu hồi mọi tài khoản org và cá nhân.
5. Kho cũ được nhập một lần: tài khoản dùng được ngay, file cũ đổi tên, chạy lại không nhập hai lần.
6. Hồ sơ `picked` xin `drive.file`, không xin `drive.readonly`; tài khoản cũ vẫn đọc được.
7. Cassette: mọi endpoint dùng tới khớp hình dạng tài liệu, request ghi dùng `RAW`, không secret nào trong bản ghi
   request; rate limit thử lại; 5xx thử lại cho lệnh đọc.
8. Smoke plan xanh trên fake, đỏ `account_not_connected` khi chưa kết nối; `npm run connectors:smoke` thiếu biến →
   `skipped`.
9. Trình duyệt: admin kết nối Google (màn đồng ý giả), chọn tool, thẻ khỏe, chi tiết có tài khoản; người dùng chat,
   agent gọi `drive_search`, kết luận cite kết quả; ngắt kết nối giữ tool (Spec 092).
10. Phần 2: chọn file qua Picker giả → tài sản của tài khoản có file và thư mục (`contents`), tool đọc được file đã
    chọn ở hồ sơ `picked`.
11. Phần 2: state của Picker không dùng được ở callback OAuth và ngược lại; dùng một lần; org khác không dùng được;
    trang thật không chứa token của server; thiếu khóa Picker → 409 `connector_picker_not_configured`.
12. Phần 2 (trình duyệt): thành viên kết nối tài khoản cá nhân, bấm Chọn file cho cAI, chọn ở cửa sổ con, cửa sổ tự
    đóng, thông báo số mục, danh sách mục đã chọn mở sẵn có loại, trạng thái thư mục và link; điện thoại, giao diện
    tối không tràn ngang.

## Verification

Phần 1 (cloud container, PostgreSQL 16 cục bộ cổng 5433, Chromium):

- `uv run --directory backend pytest tests/unit/test_mcp_google*.py tests/unit/test_connector_kit.py
  tests/unit/test_connector_accounts_platform.py` — tiêu chí 1–8.
- `CAI_TEST_DATABASE_URL=… uv run --directory backend pytest tests/integration/test_connectors.py
  tests/integration/test_connectors_personal.py tests/integration/test_google_*.py tests/integration/test_meeting_flow.py
  tests/integration/test_drive_corpus_and_sheet_preview.py tests/integration/test_create_org.py`.
- `npx playwright test tests/e2e/connections.spec.ts tests/e2e/connect-card.spec.ts` — tiêu chí 9.
- Bộ đầy đủ trước khi merge: `npm run build`, `npm test`, `npm run test:api`, `npm run test:db` (kết quả ghi trong PR).

Phần 2:

- `uv run --directory backend pytest tests/unit/test_mcp_google_picker.py tests/unit/test_connector_kit.py` — tiêu chí
  10–11.
- `CAI_TEST_DATABASE_URL=… uv run --directory backend pytest tests/integration/test_connector_picker.py`.
- `npx vitest run src/components/workspace/ConnectionsView.test.tsx` (trong `apps/web`).
- `npm run test:e2e -- tests/e2e/connections-picker.spec.ts` — tiêu chí 12.

## Kết quả review

- Phần 1 (server Google trên kit, ADR 025 với mặc định `full`): build, test web, test API và test DB chạy đủ trên nhánh
  đã rebase; test DB có một test debate (`test_tree_budget_mid_debate_ends_with_limitation_and_frees_request`) lúc đỏ
  lúc xanh trên cả main, không liên quan. Lượt trình duyệt (Chromium, server Google chế độ fake): kết nối, hai tài
  khoản có nhãn, màn hình điện thoại, giao diện tối, ngắt một tài khoản; `connections.spec.ts` và
  `connect-card.spec.ts` xanh.
- Phần 2 (Picker, đổi mặc định sang `picked`): `npm run build`, `npm test` (web), `npm run test:api`, `npm run test:db`
  và toàn bộ `npm run test:e2e` xanh trên nhánh đã rebase. Lượt trình duyệt (Chromium, server Google chế độ fake,
  `tests/e2e/connections-picker.spec.ts`, `@goal:J2 @ns:AP-1 @ns:AP-2`): thành viên kết nối tài khoản cá nhân, dòng tài
  khoản mời "Chọn file cho cAI", trang chọn file mở ở cửa sổ con, chọn một file và một thư mục, cửa sổ tự đóng, thông
  báo "Đã thêm 2 mục cho cAI.", danh sách tài sản mở sẵn (file, thư mục "cAI đọc cả thư mục", link mở Google Drive),
  điện thoại + giao diện tối không tràn ngang. Ảnh: `/mnt/project-files/reviews/spec-131-picker/`.
- Lỗi lượt trình duyệt bắt được và đã sửa: CSP `form-action 'self'` của trang chọn file giả chặn redirect 303 về
  trang Kết nối (thêm origin trang trả về); danh sách tài khoản cá nhân không có khóa cache nên tải lại làm mất trạng
  thái mở danh sách tài sản (thêm khóa cache, giữ dữ liệu cũ khi tải lại).
- Sau rebase: test web của trang chọn file đỏ một lần khi chạy cả bộ. Nguyên nhân thật: listener nhận kết quả gắn trong
  effect sau lần render "đang chờ", nên kết quả về sớm bị lỡ. Sửa: một listener suốt đời component, tài khoản đang chờ
  nằm trong ref đặt ngay khi mở cửa sổ con. Chạy lại: web 1036 xanh, API 2960 xanh, DB 1593 xanh + 1 test
  `test_worker_leader_is_held_by_one_process_until_released` đỏ khi chạy cả bộ (xanh khi chạy riêng và cả file, không
  liên quan), E2E 59 xanh, 3 bỏ qua.
- Chưa chạy: Google Picker thật (chờ API key và app id của owner, owner action G2).
