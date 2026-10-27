# SPEC 057 — Đăng nhập bằng Google và đặt lịch họp qua Google Calendar cá nhân

> Tên tool đổi theo [Spec 063](063-tools-skills-naming-and-capabilities.md): `find_meeting_time` → `calendar_find_free_slots`, tool_id `personal_calendar_*` → `calendar_*`, effect `lich_hop_tao|doi|huy` → `calendar_create|update|delete_event`.

- Trạng thái: **Approved (thiết kế)** — Project Lead chốt qua trao đổi 05/10/2026 (grilling Q1–Q14, mục Quyết định);
  văn bản chờ Project Lead review khi mở PR.
- Issue/PR: bổ sung khi mở PR
- Owner và nhóm phối hợp: platform (BE/FE), DEVOPS (Google Cloud)
- Người/ngày phê duyệt: Project Lead — 05/10/2026 (thiết kế)

**Thay đổi scope:** đưa một phần F24 (SSO, đang "Hoãn" trong [Scope](../scope.md)) vào làm: đăng nhập bằng Google cho
từng người. Settings mock vẫn ngoài phạm vi. Spec này dùng nền [Spec 032 per-user](032-per-user-google-oauth.md)
(`google-personal`, tool `personal_*`, header `X-Cai-Subject-Id`) — code đã có; spec 032 per-user coi như được duyệt
cùng lúc cho phần Calendar mà spec này dùng.

## Mục tiêu

1. Mỗi người trong org (người thật hoặc tài khoản demo) đăng nhập cAI bằng **tài khoản Google của chính họ** qua trang
   đăng nhập chính thức của Google. Tài khoản Google gắn với đúng một người (principal) trong cAI; người đó mang role
   như hiện nay.
2. Người dùng nhờ agent **đặt lịch họp** với đồng nghiệp trong org: agent tìm giờ mọi người cùng rảnh, đề xuất sự kiện,
   người yêu cầu duyệt, sự kiện tạo trên Google Calendar của người yêu cầu và Google gửi lời mời cho người được mời.
3. Giữ bộ chọn "người mẫu" (dev identity) ở `local`/`test`/`demo` để đổi người nhanh khi kiểm thử.

Demo GSM: tài khoản Google ingestion của org (Gmail demo, email không ghi vào repo) = tài khoản Google của org (kết nối Drive, giữ nguyên) **và** của `user-fleet-admin`
(Quản trị org). Hai tài khoản Google mới cho `user-fleet-manager` và `user-fleet-workshop`. `user-fleet-director` không có
tài khoản Google ở demo (chỉ dùng bộ chọn người mẫu; không mời họp được).

## Ngoài phạm vi

- SSO doanh nghiệp khác (SAML, Microsoft, OIDC chung), SCIM, tự đăng ký tài khoản.
- Mời người ngoài org (email bất kỳ); lịch phòng họp/tài nguyên; sự kiện lặp.
- Agent đọc nội dung lịch của người khác (chỉ khối bận, xem §4).
- Xác minh app với Google (verification) — vận hành, xem §7.
- Thay Settings mock; xóa dev identity (vẫn cần cho test/demo).

## Quyết định (trao đổi 05/10/2026)

| # | Quyết định |
| --- | --- |
| Q1 | Đăng nhập Google **song song** bộ chọn người mẫu. Bộ chọn chỉ ở `local`/`test`/`demo` (luật hiện có); `production` chỉ có Google. Khi dùng bộ chọn: banner "Đang dùng tài khoản mẫu — không đăng nhập Google". |
| Q2 | Admin nhập **email Google** của từng người trước. Lần đăng nhập đầu: email đã xác minh (`email_verified`) khớp → lưu `sub` của Google; từ đó khớp theo **`sub`** (không theo email). Tài khoản không khớp → từ chối "Tài khoản Google này chưa được cấp quyền vào cAI". |
| Q3 | Liên kết email/`sub` ↔ người lưu trong **DB**, sửa ở `/members` (cột "Tài khoản Google", "Gỡ liên kết") bởi người có `role.manage`; không ghi email thật vào repo. |
| Q4 | Đăng nhập chỉ xin `openid email profile` (trang đăng nhập Google chính thức, Authorization Code + PKCE, `prompt=select_account`). ~~Calendar kết nối **riêng** ở Cài đặt › Kết nối~~ — **sửa 06/10/2026** (xem "Sửa đổi 06/10/2026"): Calendar vẫn là kết nối riêng (connector `google-personal`, Spec 032, client OAuth của MCP server) nhưng được **mời ngay sau khi đăng nhập Google** và **bắt buộc cùng tài khoản Google** với tài khoản đăng nhập. cAI không giữ token API Google; token Calendar ở MCP server Google như hiện nay. |
| Q5 | Luồng họp: nhờ agent → agent tìm giờ → đề xuất effect tạo sự kiện → requester duyệt → tạo trên lịch chính của requester, mời người tham dự, Google gửi lời mời. |
| Q6 | Tìm giờ rảnh: chỉ **khối bận** (không tiêu đề/người/địa điểm), qua token của **chính** người được mời, chỉ khi người đó **cho phép** (Q14). Không cho phép → agent chỉ dựa lịch của requester và ghi rõ trong đề xuất. |
| Q7 | ~~Agent mới "Lịch họp"~~ — **sửa 05/10/2026:** không tách agent; **A01** có tool/effect lịch họp và tự đặt lịch. Role `truong-xuong` được `agent.execute` trên A01 (Q34 04/10). |
| Q8 | OAuth client **thứ hai** (cho đăng nhập cAI) trong **cùng Google Cloud project đang chứa OAuth client của MCP Google** (project tạo bằng tài khoản cá nhân của Project Lead; tài khoản Google của org không cần là chủ project); secret riêng, không dùng chung với MCP server. |
| Q9 | Phiên đăng nhập: cookie httpOnly do cAI cấp (7 ngày); "Đăng xuất" về trang đăng nhập. |
| Q10 | `/members`: cột "Tài khoản Google" (email, trạng thái "đã liên kết"/"chưa đăng nhập lần nào"), sửa/gỡ bởi `role.manage`. |
| Q11 | Mặc định họp: múi giờ `Asia/Ho_Chi_Minh`, giờ làm việc **09:30–17:30** khi tìm giờ, thêm link **Google Meet**, Google gửi email mời (`sendUpdates=all`). |
| Q12 | Chỉ mời **thành viên org có email Google đã liên kết**. |
| Q13 | Agent dời/hủy được **chỉ** sự kiện do requester tổ chức; mỗi thay đổi là một đề xuất cần duyệt. |
| Q14 | Công tắc "Cho đồng nghiệp xem lúc rảnh/bận" ở mục "Tài khoản Google của bạn"; **mặc định bật** (demo org), người dùng tự tắt; admin chỉ xem, không bật/tắt hộ. |

### Sửa đổi 06/10/2026 — kết nối Calendar ngay khi đăng nhập, cùng tài khoản (Q4)

> Phần "mời kết nối ngay sau đăng nhập" bị thay bởi [Spec 174](174-google-sign-in-only-signs-in.md): đăng nhập chỉ đăng
> nhập, kết nối ở Cài đặt › Kết nối hoặc thẻ Kết nối trong hội thoại. Luật cùng tài khoản (`expected_email`) giữ nguyên.

Project Lead phát hiện: người đăng nhập bằng tài khoản A nhưng kết nối Calendar bằng tài khoản B (không có gì chặn), nên
cuộc họp được tạo trên lịch của B. Project Lead duyệt phương án A:

1. **Chặn khác tài khoản (MCP server Google).** Bắt đầu kết nối tài khoản cá nhân (`POST /admin/oauth/start`, có
   `subject`) nhận thêm `expected_email` (tùy chọn) và `return_path` (tùy chọn, đường dẫn tương đối). Cả hai lưu cùng
   state phía server (callback không nhận lại từ trình duyệt). Có `expected_email` → authorization URL thêm
   `login_hint=<email>` (Google chọn sẵn tài khoản); ở callback email trong ID token khác `expected_email` (không phân
   biệt hoa thường) → **thu hồi token vừa nhận, không lưu** (tài khoản đang kết nối, nếu có, giữ nguyên), trình duyệt về
   `…?connector=<id>&oauth=error&reason=account_mismatch`. Không có `expected_email` → như trước. `return_path` → trình
   duyệt về `<origin của CAI_GOOGLE_MCP_RETURN_URL><return_path>` thay cho trang Kết nối. Server lên 1.6.0.
2. **cAI gửi email yêu cầu.** Người đã có email Google liên kết (`google_identities.email`, §2) bấm Kết nối ở Cài đặt ›
   Kết nối hoặc đi qua bước nối tiếp đăng nhập → cAI gửi `expected_email` = email đó. Người chưa liên kết (người mẫu)
   giữ hành vi cũ. `GET /connectors/my` trả thêm `expected_email` để FE nói rõ phải chọn tài khoản nào.
3. **Nối tiếp đăng nhập.** Callback đăng nhập Google thành công, nếu (a) org đã bật mục danh mục `user_oauth` (mục đầu
   tiên theo thứ tự danh mục có tool bind trong Template hiện hành — ở GSM là `google-personal`), (b) tài khoản cá nhân
   của người này `not_connected` hoặc `reauth_required`, (c) MCP server trả lời → thay vì về `next`, cAI bắt đầu kết nối
   với `expected_email` = email vừa đăng nhập, `return_path` = `/api/v1/auth/google/calendar-return?next=<next>`, và
   chuyển trình duyệt tới màn đồng ý của Google. Quyền + audit như nút Kết nối (`identity.link` trên chính mình,
   `connector.account_linked`). Thiếu điều kiện nào, môi trường `production` (route kết nối cá nhân chỉ chạy ở
   local/test/demo), hoặc lỗi bất kỳ → về `next` như trước: đăng nhập không bao giờ hỏng vì Calendar.
4. **Hủy = vẫn vào.** Route công khai `GET /api/v1/auth/google/calendar-return` đổi kết quả thành `next` kèm
   `calendar=connected` | `skipped` (hủy/từ chối ở Google) | `error` (+ `reason`, ví dụ `account_mismatch`) và
   `connector`. FE: `skipped` → thông báo đóng được "Chưa kết nối Google Calendar — agent không đặt lịch họp được cho bạn" + nút
   "Kết nối"; lần đăng nhập Google sau lại mời nếu vẫn chưa kết nối. `account_mismatch` → "Bạn đã chọn tài khoản Google
   khác với tài khoản đăng nhập ({{email}}). Hãy chọn đúng tài khoản." (cả sau bước nối tiếp và ở trang Kết nối).
5. Đăng nhập bằng người mẫu (`X-Dev-User`) không có bước nối tiếp.

Không đổi: Calendar vẫn dùng client OAuth và token store của MCP server (không gộp scope vào client đăng nhập), Spec 032
subject = initiator. Tài khoản Calendar **đã** kết nối nhầm trước sửa đổi này không tự bị phát hiện: người dùng Ngắt kết
nối rồi Kết nối lại (lúc đó mới bị kiểm email).

## Thiết kế

### 1. Đăng nhập bằng Google (backend `api/`, `task_services/`)

- Env (bắt buộc khi bật): `CAI_GOOGLE_SIGNIN_CLIENT_ID`, `CAI_GOOGLE_SIGNIN_CLIENT_SECRET`,
  `CAI_GOOGLE_SIGNIN_REDIRECT_URI` (mặc định `http://localhost:5173/api/v1/auth/google/callback` — đi qua proxy Vite để
  cookie cùng origin với web), `CAI_SESSION_SECRET` (ký cookie). Thiếu biến → nút Google ẩn (`GET /auth/config`), route
  trả 404 `google_signin_disabled`. Validate trong `runtime_config` như T08.
- `GET /api/v1/auth/google/start?next=` → 302 tới `accounts.google.com` (Authorization Code + PKCE S256, `state` + `nonce`
  một lần, TTL 10 phút, lưu server-side hash; `scope=openid email profile`; `prompt=select_account`). `next` chỉ nhận
  đường dẫn tương đối của web.
- `GET /api/v1/auth/google/callback` → đổi code, **xác minh ID token** (chữ ký JWKS của Google, `iss`, `aud`=client id,
  `exp`, `nonce`), yêu cầu `email_verified`. Khớp: theo `sub` đã lưu; chưa có `sub` → theo email đã nhập (không phân biệt
  hoa thường) và lưu `sub`. Không khớp / người bị tắt → 302 về `/login?error=google_not_linked` (không lộ tồn tại). Khớp →
  tạo phiên, đặt cookie `cai_session` (httpOnly, `SameSite=Lax`, `Secure` khi không phải `local`), 302 về `next`.
- Phiên: bảng `user_sessions` (hash của token, org, principal, `created_at`, `expires_at` 7 ngày, `revoked_at`,
  `auth_method = google`). `POST /api/v1/auth/logout` thu hồi phiên, xóa cookie. `GET /api/v1/auth/me` → principal, org,
  tên hiển thị, `auth_method` (`google` | `dev`).
- **Nhận diện request:** `verified_user_id` đổi thành: cookie phiên hợp lệ → principal của phiên (mọi môi trường); không có
  cookie → `X-Dev-User` chỉ khi dev identity bật (luật cũ). Có cả hai → cookie thắng. Mọi bước authorize/approval/audit
  phía sau không đổi. Audit `auth.signed_in` / `auth.signed_out` / `auth.signin_denied` (không ghi token, chỉ email đã
  che một phần cho denied).
- Route mới qua `PlatformServices.authorize` khi có principal; route start/callback/config là công khai (ghi rõ lý do
  trong `route_authorization.py`).

### 2. Liên kết tài khoản Google ↔ người (Q2, Q3, Q10)

- Bảng `google_identities` (org, principal UNIQUE, `email` (lowercase), `sub` NULL tới lần đăng nhập đầu, UNIQUE toàn cục
  theo `sub` và theo email đang dùng, `linked_at`, `updated_by`, version). Migration mới sau head hiện tại.
- Action mới **không thêm**: sửa liên kết dùng `role.manage` trên org (người quản lý role/người). Đọc: người trong org
  thấy email của đồng nghiệp ở danh bạ (cần cho mời họp) — trả trong `GET /members` field `google_email` + `google_linked`.
- Routes: `PUT /api/v1/members/{id}/google-identity` (email; đổi email → xóa `sub`), `DELETE …/google-identity` (gỡ; phiên
  Google đang mở của người đó bị thu hồi). Audit `identity.google_linked|unlinked`.

### 3. Calendar cá nhân (MCP server `tools/mcp_google`, Spec 032)

- `personal_calendar_create_event` / `update_event`: thêm tham số `add_meet_link` (mặc định true → `conferenceData`
  `hangoutsMeet`, `conferenceDataVersion=1`) và gửi `sendUpdates=all`. Bản fake mô phỏng link Meet.
- Endpoint quản trị mới (bearer + org header, **không phải tool của model**): `POST /admin/calendar/freebusy` — body
  `{subjects: [...], time_min, time_max, timezone}` → mỗi subject: `busy: [{start,end}]` lấy bằng **token của chính subject**
  (FreeBusy API trên lịch `primary`) hoặc `status: not_connected | error`. Không trả gì ngoài khối bận.

### 4. Tìm giờ họp — tool platform `find_meeting_time` (Q6, Q11, Q12, Q14)

Tool built-in của platform (không phải MCP), bind cho agent trong Template như tool platform khác. Đầu vào:
`attendee_ids` (principal id trong org; tối đa 10), `duration_minutes`, `window_start`/`window_end` (ngày hoặc RFC3339;
mặc định hôm nay → 5 ngày làm việc), tùy chọn `earliest`/`latest` trong ngày. Platform:

1. Kiểm attendee là người của org, có `google_identities` đã liên kết → không thì báo trong kết quả
   (`not_invitable`, lý do), không lỗi run.
2. Subject được hỏi khối bận = requester (initiator của run, luôn) + attendee **đã bật** chia sẻ rảnh/bận (Q14) và đã kết
   nối `google-personal`. Gọi `/admin/calendar/freebusy`.
3. Trả tối đa 5 khung giờ trống chung trong giờ làm việc 09:30–17:30 `Asia/Ho_Chi_Minh` (cấu hình org mặc định trong
   env/settings, không hardcode trong code nghiệp vụ), kèm danh sách attendee `{principal_id, display_name, email,
   availability_known: bool}` để agent điền vào sự kiện và nói rõ ai chưa biết lịch.
- Kết quả chỉ chứa khung trống và cờ; không chứa khối bận của từng người (tránh lộ lịch từng người qua model).
- Audit `calendar.freebusy_checked` (requester, số subject, không có thời gian bận).

### 5. Ghi sự kiện qua effect (Q5, Q12, Q13)

- Template GSM `effects.yaml`: `lich_hop_tao` (`kind: tool`, `tool: personal_calendar_create_event`), `lich_hop_doi`
  (`personal_calendar_update_event`), `lich_hop_huy` (`personal_calendar_delete_event`), `requires_approval: true`.
- Kiểm ở platform khi đề xuất/áp dụng: mọi email trong `attendees` ∈ email Google đã liên kết của org (Q12) → không thì 422
  `attendee_not_in_org`; update/delete chỉ khi requester là organizer (MCP server kiểm `organizer.self` bằng token của
  requester, lỗi `not_organizer`). Thẻ duyệt hiện: tiêu đề, giờ (giờ VN), người mời (tên), link Meet sẽ tạo.
- Chạy dưới token của requester (subject = initiator, Spec 032); chưa kết nối → `user_account_not_connected`, agent báo
  "Bạn cần kết nối Google Calendar ở Cài đặt › Kết nối".

### 6. Lịch họp trong A01 (Q7, sửa 05/10/2026) — Template `green_sm_fleet`

_Sửa 05/10/2026: bỏ agent riêng; các mục dưới áp cho A01 (`gsm-quan-ly-doi-xe`) thay cho `gsm-lich-hop`; không còn
cạnh giao việc/phòng/grant riêng cho Lịch họp._


- `agents/gsm-lich-hop.yaml` (display "Lịch họp"): tool `find_meeting_time`, `personal_calendar_list_events`, các effect
  §5; không đọc Drive/fleet-db. Instructions ngắn: hỏi lại khi thiếu thời lượng/người; đề xuất ≤3 khung; luôn nói ai chưa
  biết lịch rảnh.
- A01 `delegates_to` thêm `gsm-lich-hop`; `rooms.yaml` thêm agent vào phòng "Điều hành đội xe". Grant `agent.execute` cho
  role `quan-ly-doi-xe`, `truong-xuong`, `org-admin`.
- Bật connector `google-personal` cho org là thao tác admin ở Cài đặt › Kết nối (không seed), như Spec 032.

### 7. FE (`apps/web/`)

- `LoginView`: nút **"Đăng nhập bằng Google"** (khi `GET /auth/config` báo bật) phía trên bộ chọn người mẫu; hiện lỗi
  `google_not_linked`. Bộ chọn người mẫu giữ nguyên (ẩn khi dev identity tắt).
- Phiên Google: client không gửi `X-Dev-User` (cookie đi kèm cùng origin); danh tính lấy từ `GET /auth/me`. Đăng xuất gọi
  `/auth/logout`. Đang dùng người mẫu → banner Q1.
- `/members`: cột "Tài khoản Google" + sửa/gỡ (Q10).
- Cài đặt › Kết nối, mục "Tài khoản Google của bạn": công tắc Q14 (`PUT /api/v1/me/preferences` thêm
  `calendar_freebusy_shared`, mặc định true; lưu `user_preferences`, cột mới).
- Thẻ duyệt sự kiện: hiển thị §5.

### 8. Vận hành Google Cloud (DEVOPS, ghi trong `docs/guides/google-workspace-setup.md`)

1. Project đang chứa OAuth client của MCP Google (không phụ thuộc tài khoản chủ project; nên thêm tài khoản Google ingestion của org làm Owner ở IAM và đặt làm "User support email" để người dùng demo không thấy email cá nhân) › APIs & Services › Credentials › tạo OAuth client "Web application" thứ hai,
   Authorized redirect URI `http://localhost:5173/api/v1/auth/google/callback` (+ URL demo nếu có).
2. OAuth consent screen: thêm hai tài khoản demo mới làm **Test users** khi còn "Testing". Đăng nhập (chỉ
   openid/email/profile) không bị hạn 7 ngày; kết nối Calendar/Drive bị hạn 7 ngày khi còn "Testing" → chuyển "In
   production" (không xin verification; ≤100 user, người dùng thấy màn "Google chưa xác minh ứng dụng" một lần).
3. Bật Google Calendar API trong project (Drive/Sheets đã bật).
4. `.env`: bốn biến §1. `server.env` của MCP không đổi.

## Phạm vi file/module

`backend/api/` (auth routes, `dev_identity.py` → nhận diện chung), `backend/task_services/` (auth, members, calendar),
`backend/persistence/schema.py` + migration mới, `backend/runtime_config.py`, `backend/tests/route_authorization.py`,
`tools/mcp_google/` (Meet, sendUpdates, freebusy admin, kiểm organizer), `templates/green_sm_fleet/` (agent, effects,
rooms, roles, A01), `contracts/`, `apps/web/src/` (login, client, members, connections, approval card), docs
(`docs/guides/google-workspace-setup.md`, `docs/implementation/platform-core.md`, `docs/scope.md` F24 ghi chú).

## Dependency và contract

- Contract mới: `/auth/config|me|logout|google/start|google/callback`, `/members/{id}/google-identity`,
  `MemberView.google_email|google_linked`, `UserPreferences.calendar_freebusy_shared`, tool `find_meeting_time`.
  Sửa đổi 06/10/2026: `/auth/google/calendar-return`, `MyConnectorsView.expected_email`; giao thức quản trị MCP
  `POST /admin/oauth/start` thêm `expected_email`, `return_path`, lỗi `account_mismatch`.
- Không đổi: grant/authorize, approval, Spec 032 subject = initiator.

## Acceptance criteria

1. Có client đăng nhập: nút Google hiện; tài khoản có email đã nhập đăng nhập được, lần sau khớp theo `sub` dù email trong
   DB đổi; tài khoản lạ → `/login?error=google_not_linked`, audit `auth.signin_denied`.
2. ID token sai `aud`/`iss`/`nonce`/hết hạn/chữ ký → từ chối (test với JWKS giả).
3. Phiên cookie dùng được ở mọi route như `X-Dev-User`; `logout` và gỡ liên kết thu hồi phiên; `production` không nhận
   `X-Dev-User`.
4. `role.manage` sửa/gỡ email ở `/members`; người không có quyền → 403; email trùng người khác → 409.
5. `find_meeting_time` chỉ hỏi khối bận của requester + attendee đã bật chia sẻ và đã kết nối; tắt chia sẻ → không hỏi
   (test kiểm danh sách subject gửi đi); kết quả không chứa khối bận từng người.
6. Effect tạo sự kiện: attendee ngoài org → 422 `attendee_not_in_org`; duyệt → sự kiện trên lịch requester (fake), có link
   Meet, `sendUpdates=all`; dời/hủy sự kiện người khác tổ chức → `not_organizer`.
7. @A01 "đặt họp…" trong phòng hoặc hội thoại riêng: A01 tìm giờ và đề xuất sự kiện (sửa 05/10/2026, không còn agent Lịch họp).
8. Không có email/secret thật trong repo; secret không vào log.

## Verification

- Unit: xác minh ID token (JWKS giả), khớp sub/email, cookie/phiên, `find_meeting_time` (chọn subject, giờ làm việc,
  múi giờ), kiểm attendee.
- Integration (scripted model, MCP Google fake): đăng nhập giả lập callback → phiên → gọi route; luồng đặt họp A01 → Lịch
  họp → effect → duyệt → sự kiện fake có Meet; freebusy opt-out.
- FE (Vitest): nút Google theo config, lỗi `google_not_linked`, banner người mẫu, cột Tài khoản Google, công tắc Q14.
- Thủ công (sau khi có tài khoản và client thật): đăng nhập hai tài khoản demo, kết nối Calendar, đặt họp thật.

## Kết quả review

Thực hiện 05/10/2026 (chưa review). Khác thiết kế:

- `google-personal` được **khai trong Template** (tool `personal_calendar_*` có `account: user`) vì agent Lịch họp cần tool
  lúc seed; sau seed trang Kết nối hiện connector đã bật. Mỗi người vẫn tự kết nối tài khoản của mình (§6 nói admin bật).
- Thêm mã lỗi đăng nhập `google_cancelled`, `google_failed` (FE hiện thông báo chung); email chưa xác minh → `google_not_linked`.
- Đổi email Google của một người cũng thu hồi phiên đang mở; xóa sự kiện cũng gửi `sendUpdates=all`.
- Kết quả `find_meeting_time` có thêm `now` (giờ thật của org) để agent tính "hôm nay"; agent Lịch họp dùng giờ thật,
  không dùng `sim_now`.
- Effect mang trường Template mới `attendee_field` để platform kiểm người mời (§5).
- Env tùy chọn: `CAI_MEETING_TIMEZONE`, `CAI_MEETING_WORKDAY_START|END`, `CAI_MEETING_WORKDAYS`. Migration `0053_google_sign_in`.
- Nút sửa/gỡ ở `/members` hiện khi người dùng có `role.manage` **và** `admin.view` (dò quyền qua `GET /admin/roles`).
- Chưa chạy với Google thật (JWKS/token giả, MCP Google fake); A01 → Lịch họp trong GSM mới kiểm ở mức cấu hình.
