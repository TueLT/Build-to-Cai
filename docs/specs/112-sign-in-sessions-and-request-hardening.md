# SPEC 112 — Đăng nhập, phiên và lớp chặn request (CSRF, header bảo mật, giới hạn tần suất)

- Trạng thái: **Approved** — quyết định theo phê duyệt thường trực của owner ngày 21/10/2026 (plan production, bước 3,
  check B5 và một phần B7; hàng north-star ST-5).
- Issue/PR: bổ sung khi mở PR
- Owner và nhóm phối hợp: BE (API, auth), FE (Cài đặt › Phiên đăng nhập), vận hành (WAF và header ở CloudFront, bước 2)
- Người/ngày phê duyệt: owner (Project Lead), phê duyệt thường trực 21/10/2026 ("Approve everything for me while executing
  the plan")
- Nền: [Spec 057](057-google-sign-in-and-meetings.md) (đăng nhập Google, phiên cookie), [Spec 098](098-self-serve-org-signup.md)
  (tự đăng ký), [Spec 110](110-row-level-security-and-tenant-isolation.md) (RLS), [Spec 140](140-commercial-grade-ux.md)
  §4 và §9 (registry Cài đặt, hợp đồng API phiên đã thống nhất với bước 8)

## Bối cảnh

Đăng nhập Google và phiên cookie `cai_session` đã có từ Spec 057: cookie httpOnly, `SameSite=Lax`, `Secure` ngoài
`local`, sống 7 ngày, chỉ lưu hash của token. Còn thiếu những thứ một SaaS thương mại cần:

- Người dùng không xem được mình đang đăng nhập ở đâu và không đăng xuất được máy khác.
- Phiên chỉ có hạn tuyệt đối 7 ngày, không có hạn khi không dùng.
- Chống CSRF đang dựa vào `SameSite=Lax` và việc mutation cần header `Idempotency-Key` + JSON. Không có lớp nào chặn
  request từ subdomain cùng site, và vài route POST không cần header riêng (ví dụ `/auth/logout`).
- Response của API không có header bảo mật (`nosniff`, chống nhúng khung, `no-store`).
- Ngoài giới hạn tự đăng ký 20 org mỗi ngày, không có giới hạn tần suất nào ở app. Một người có thể mở hàng nghìn
  `state` đăng nhập, chiếm hết suất đăng ký trong ngày, hoặc một org gửi việc liên tục.
- Ở production, mọi lệnh sửa cấu hình (agent, role, connector, Template, space) bị chặn cứng bằng
  `demo_features_allowed()` (chỉ chạy ở `local`/`test`/`demo`). Đó là chặn theo môi trường, không phải theo quyền: admin
  thật của khách hàng không cấu hình được tổ chức của mình.

## Nghiên cứu

- OWASP *Session Management Cheat Sheet*: hạn khi không dùng và hạn tuyệt đối kiểm ở server; cho người dùng xem phiên
  đang mở và tự đăng xuất phiên khác; IP và User-Agent chỉ dùng để phát hiện, không làm khóa cứng (NAT, proxy, giả mạo);
  log vòng đời phiên nhưng không log token thô.
  <https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html>
- NIST SP 800-63B-4 §2.1–2.2 (reauthentication): AAL1 hạn tuyệt đối "SHOULD be no more than 30 days", không bắt buộc
  hạn khi không dùng; AAL2 tối đa 24 giờ tuyệt đối và 1 giờ không dùng.
  <https://pages.nist.gov/800-63-4/sp800-63b.html>
- OWASP *CSRF Prevention Cheat Sheet*: Fetch Metadata (`Sec-Fetch-Site`) là tín hiệu chính, từ chối request đổi trạng
  thái từ site khác; thiếu header thì phải có lớp dự phòng (Origin, token, hoặc header riêng buộc preflight CORS).
  <https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html>
- web.dev, *Protect your resources from web attacks with Fetch Metadata*: chính sách cách ly tài nguyên (cho request
  không có Fetch Metadata đi qua, chặn cross-site không phải điều hướng, kiểm trước khi xác thực).
  <https://web.dev/articles/fetch-metadata>
- OWASP *REST Security Cheat Sheet*: header cho response API (`Cache-Control: no-store`,
  `Content-Security-Policy: frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, HSTS); trả
  `429 Too Many Requests` khi request đến quá nhanh.
  <https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html>
- OWASP API Security Top 10 2023, *API4 Unrestricted Resource Consumption*: giới hạn theo client và theo thao tác tốn
  tài nguyên, giới hạn chi cho dịch vụ bên thứ ba.
  <https://owasp.org/API-Security/editions/2023/en/0xa4-unrestricted-resource-consumption/>
- Tham chiếu sản phẩm: trang "Sessions" của GitHub và "Your devices" của Google liệt kê thiết bị, lần dùng cuối, vị trí
  gần đúng, nút đăng xuất từng phiên và "đăng xuất mọi nơi khác". cAI làm cùng dạng.

## Mục tiêu

1. Người đăng nhập bằng Google xem được các phiên của mình (thiết bị, lần dùng cuối, IP rút gọn) và đăng xuất từng phiên
   hoặc mọi phiên khác; có audit.
2. Phiên hết hạn khi không dùng quá một ngưỡng, ngoài hạn tuyệt đối 7 ngày.
3. Request đổi trạng thái từ site khác (kể cả subdomain cùng site) bị từ chối trước khi chạm logic nghiệp vụ.
4. Mọi response API có header bảo mật mặc định.
5. Các điểm không cần đăng nhập (bắt đầu đăng nhập, tạo org) và việc gửi việc của một tenant có giới hạn tần suất bền
   qua nhiều instance API; vượt giới hạn trả 429 có `Retry-After`.
6. Production cấu hình được theo quyền: sửa cấu hình qua `PlatformServices.authorize` + audit như mọi môi trường.
7. Dev identity và người mẫu vẫn tắt ở production (đã có, giữ bằng test).

## Ngoài phạm vi

- MFA riêng của cAI. Đăng nhập là Google; MFA do tài khoản Google (và Google Workspace của khách) quản lý.
- SSO SAML/OIDC của doanh nghiệp, SCIM.
- CSP cho SPA. Thẻ HTML (Spec 068, 084) chạy trong iframe `srcdoc`, kế thừa CSP của trang; cần bước 8 đo trước khi bật
  (ghi ở §9, phần việc của bước 2/8).
- Chống DDoS và giới hạn theo IP ở quy mô lớn: WAF ở CloudFront (bước 2, Spec 100) làm.
- Giới hạn chi tiêu model theo org: bước 4 (402 `usage_cap_reached`, Spec 140 §9).
- Thiết lập hạn phiên theo từng org (quản trị viên chọn). Một giá trị cho cả deployment ở vòng này.

## Quyết định

Tất cả quyết định dưới đây ghi theo phê duyệt thường trực của owner ngày 21/10/2026.

### §1 Hạn phiên

- Giữ hạn tuyệt đối 7 ngày (`SESSION_TTL_SECONDS`), nằm trong mức AAL1 của NIST (≤ 30 ngày). Phiên đăng nhập bằng Google:
  đăng nhập lại chỉ một cú bấm, và Google tự áp MFA của tài khoản.
- Thêm hạn khi không dùng: `CAI_SESSION_IDLE_SECONDS`, mặc định 86400 (24 giờ), khoảng hợp lệ 900–604800. Phiên có
  `last_seen_at` cũ hơn ngưỡng coi như hết hạn (kiểm ở server trong `resolve_session`, cùng câu truy vấn với hạn tuyệt đối).
- `last_seen_at` cập nhật tối đa 5 phút một lần mỗi phiên (một câu `UPDATE … WHERE last_seen_at < now() - 5 phút`), để
  mỗi request không thành một lần ghi.
- Lý do không chọn mức AAL2 (24 giờ tuyệt đối, 1 giờ không dùng): agent làm việc dài, người dùng giao việc rồi quay lại
  sau; 1 giờ buộc đăng nhập lại nhiều lần mỗi ngày. Mức này đổi được bằng env khi khách cần chặt hơn.

### §2 Dữ liệu phiên

Migration thêm vào `user_sessions`: `last_seen_at` (mặc định = `created_at`), `user_agent` (Text ≤ 256 ký tự, cắt bớt),
`ip_hint` (IPv4 giữ 3 octet đầu, ví dụ `113.161.42.0/24`; IPv6 giữ /48). Không lưu IP đầy đủ: đủ để người dùng nhận ra
"đây không phải tôi", ít dữ liệu cá nhân hơn (PDPL). Không khóa phiên theo IP hay User-Agent (OWASP: chỉ để phát hiện).

IP của client lấy bằng `client_ip(request)`: mặc định là `request.client.host` (uvicorn đã xử lý `--proxy-headers`).
`CAI_TRUSTED_PROXY_HOPS=N` (0–5, mặc định 0) lấy phần tử thứ N từ phải của `X-Forwarded-For`, cho deployment sau
CloudFront + ALB, nơi phần đầu của `X-Forwarded-For` do client tự gửi được. Bước 2 đặt giá trị này trên AWS.

### §3 API phiên (hợp đồng Spec 140 §9)

- `GET /api/v1/me/sessions` → `{items:[{session_id, current, auth_method, created_at, last_seen_at, expires_at,
  user_agent?, ip_hint?}], idle_timeout_seconds}`: phiên còn hiệu lực (chưa thu hồi, chưa hết hạn tuyệt đối hay hạn
  không dùng) của chính người gọi, mới dùng gần nhất trước; `idle_timeout_seconds` (thêm vào hợp đồng Spec 140 §9, không
  phá tương thích) để trang nói rõ phiên hết hạn sau bao lâu không dùng. Quyền `identity.read` trên chính mình (owner
  rule S2, như `/auth/me`). Đăng nhập bằng người mẫu không có dòng phiên → `items: []`.
- `DELETE /api/v1/me/sessions/{session_id}` → 204. Quyền `identity.link` trên chính mình. Phiên không thuộc người gọi,
  đã thu hồi hoặc không tồn tại → 404 `session_not_found` (không phân biệt, để không dò được ID của người khác). Xóa phiên
  hiện tại thì xóa luôn cookie. Audit `auth.session_revoked` (`resource_id` = session_id, `reason_code` = `self` hoặc
  `current`).
- `POST /api/v1/me/sessions/revoke-others` → `{revoked: n}`. Quyền `identity.link`. Thu hồi mọi phiên khác của người gọi,
  giữ phiên hiện tại; gọi bằng người mẫu (không có phiên hiện tại) → 409 `no_current_session`. Audit
  `auth.sessions_revoked_others` (`reason_code` = số phiên).
- Thu hồi tự nhiên lặp lại được (lần sau trả 404 hoặc `revoked: 0`), nên không đòi `Idempotency-Key`, như `/auth/logout`.
- Mỗi route có dòng trong `backend/tests/route_authorization.py`.

### §4 Trang "Phiên đăng nhập"

Mục `sessions` trong registry Cài đặt (`/settings/sessions`, nhóm Cá nhân), chỉ hiện khi `GET /auth/me` có
`auth_method = google`. Mỗi phiên: trình duyệt và hệ điều hành (đọc từ User-Agent), nhãn "Thiết bị này" cho phiên hiện
tại, lần dùng cuối (thời gian tương đối, tooltip giờ đầy đủ), IP rút gọn, ngày đăng nhập. Nút "Đăng xuất" từng phiên
(hỏi lại; với phiên hiện tại thì về màn đăng nhập) và "Đăng xuất mọi thiết bị khác" (hỏi lại, toast số phiên đã đăng
xuất). Có trạng thái đang tải, lỗi có thử lại, rỗng; vi và en. Hàng north-star ST-5 có test Playwright `@ns:ST-5`.

### §5 CSRF: Fetch Metadata + header riêng

Middleware `RequestGuardMiddleware` chạy trước định tuyến và xác thực. Với method không an toàn (POST, PUT, PATCH,
DELETE):

1. `Sec-Fetch-Site` là `same-origin` hoặc `none` → cho qua.
2. `Sec-Fetch-Site` là `same-site` hoặc `cross-site` → 403 `csrf_rejected`, trừ khi `Origin` nằm trong
   `CAI_ALLOWED_ORIGINS` (danh sách origin tin cậy, mặc định rỗng; cho deployment tách domain web và API).
3. Không có `Sec-Fetch-Site` (trình duyệt cũ, client không phải trình duyệt): có `Origin` thì `Origin` phải khớp
   scheme + host của request (`Host`, hoặc `X-Forwarded-Host`/`X-Forwarded-Proto` khi có) hoặc nằm trong
   `CAI_ALLOWED_ORIGINS`; `Origin: null` → 403. Không có cả hai → cho qua (client không phải trình duyệt; trình duyệt
   luôn gửi ít nhất một trong hai cho request đổi trạng thái từ trang khác).

Lớp thứ hai giữ nguyên: mutation cần `Idempotency-Key` + JSON (buộc preflight CORS; API không bật CORS nên site khác
không qua được preflight), cookie `SameSite=Lax`. Các route callback từ Google là GET (điều hướng), không bị ảnh hưởng.
Lần từ chối ghi log `security.csrf_rejected`
(method, path, `Sec-Fetch-Site`, origin), không ghi cookie.

### §6 Header bảo mật của response API

Cùng middleware, đặt khi route chưa tự đặt (route artifact HTML giữ CSP `sandbox` riêng):

- `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`.
- `Cache-Control: no-store` (dữ liệu của tenant không được nằm trong cache dùng chung).
- `Cross-Origin-Resource-Policy: same-origin`.
- `Strict-Transport-Security: max-age=31536000` khi `CAI_ENV=production` (CloudFront cũng đặt; app đặt để deployment
  không có CloudFront vẫn có).

Header của SPA (HSTS, `Permissions-Policy`, `Referrer-Policy`) đặt ở CloudFront (bước 2). Đọc chính tả (Spec 140 §8)
cần `Permissions-Policy: microphone=(self)` thay vì `microphone=()`: đã báo bước 2.

### §7 Giới hạn tần suất

Hai cơ chế, theo loại điểm cần chặn:

- **Bền, dùng chung mọi instance (Postgres):** bảng `rate_limit_windows(bucket, window_start, hits)`, khóa chính
  `(bucket, window_start)`, đếm theo cửa sổ cố định bằng một câu `INSERT … ON CONFLICT DO UPDATE SET hits = hits + 1
  RETURNING hits`. `bucket` là HMAC-SHA256 (khóa `CAI_SESSION_SECRET`) của `"<tên giới hạn>:<khóa>"`, không lưu IP thô.
  Không có cột org nên không thuộc RLS (khai trong `RLS_EXEMPT_TABLES`, không cần `system_scope`): route công khai
  chưa có phạm vi tenant vẫn đếm được. Dòng cũ hơn 2 ngày bị xóa khi ghi (xác suất 1/100 mỗi lần ghi), không cần job riêng.
  - Bắt đầu đăng nhập Google (`GET /auth/google/start`): 30 lần / 10 phút mỗi IP rút gọn
    (`CAI_SIGNIN_START_PER_10_MIN`). Quá → chuyển về `/login?error=rate_limited` (đây là điều hướng, không phải API) và log
    `security.signin_rate_limited`. Lần bị chặn rollback cùng transaction nên không đếm thêm.
  - Tạo org (`POST /auth/signup/orgs`): 3 org / ngày (giờ Việt Nam) mỗi IP rút gọn (`CAI_SIGNUP_PER_IP_PER_DAY`), ngoài
    trần 20 org / ngày của cả deployment. Chỉ lần tạo thành công được đếm (đếm sau khi seed xong, dưới khóa advisory sẵn có
    của tự đăng ký). Quá → 429 `signup_rate_limited` + audit deny; `GET /auth/signup` trả `available: false`.
- **Theo tenant, đếm trực tiếp từ dữ liệu (B7):** gửi việc mới (tạo request trong `TurnQueue.enqueue`, gồm tin nhắn của
  người và routine) bị chặn khi tenant (org gốc + các space) đã tạo `CAI_ORG_REQUESTS_PER_HOUR` request trong 60 phút
  gần nhất (mặc định 600, 0 = tắt). Đếm trên `turn_requests` (có sẵn, đúng tuyệt đối, không thêm bảng), dưới khóa
  advisory của tenant để hai request đồng thời không cùng lọt. Quá → 429 `org_request_limit_reached` kèm `Retry-After`
  (giây tới khi đủ request cũ ra khỏi cửa sổ). Ô chat hiện thông báo vi/en rõ ràng, kèm thời gian chờ. Mọi đường tạo
  request khóa tenant trước khi khóa conversation (không khóa chéo); gửi lại cùng Idempotency-Key vẫn trả kết quả cũ; tin
  nhắc nhiều agent cần đủ suất cho cả tin. Routine đến hạn khi tenant hết suất: occurrence `skipped`, audit
  `routine.skipped` (`reason_code=org_request_limit_reached`), không chạy bù (như routine nhắm agent bị tắt); bấm tay → 429.
  Lượt mở từ kết quả task (Spec 085) không bị chặn (người nhận đã làm xong việc, chặn sẽ mất kết quả) nhưng vẫn được đếm.
- **Trong process, theo người:** mutation của một principal: 120 lần / phút mỗi instance API
  (`CAI_WRITES_PER_MINUTE`, 0 = tắt). Chặn script lỗi hoặc người lạm dụng mà không tốn một lần ghi DB mỗi request.
  Quá → 429 `rate_limited` kèm `Retry-After`. Mức này không đúng tuyệt đối khi có nhiều instance (mỗi instance đếm riêng),
  chấp nhận được vì mục tiêu là chặn bùng nổ, không phải tính tiền.

Mọi 429 có `retryable: true` và `Retry-After`. FE đọc `Retry-After` vào `ApiError.retryAfter` và nói thời gian chờ trong
nhãn i18n của ba mã mới. Test integration tắt bốn giới hạn mặc định (dữ liệu dùng chung suốt phiên test); test của §7 bật
lại từng cái; E2E chạy với mặc định.

### §8 Ghi nhận đăng nhập

- Đăng nhập thành công: audit `auth.signed_in` (đã có) thêm `ip_hint` và `user_agent` vào phiên.
- Đăng nhập thất bại (không khớp người, state hết hạn, ID token sai): chưa biết org nên không ghi audit của org; ghi log
  có cấu trúc `security.signin_failed` (`reason`, `ip_hint`, không email). Log JSON đi CloudWatch (Spec 103).
- Đăng xuất, thu hồi phiên: audit như §3.

### §9 Sửa cấu hình ở production theo quyền

- Bỏ `demo_features_allowed()` và mọi chỗ gọi `require_demo_environment()` (agent, role, connector, Template, space,
  thay đổi Template, member admin, model settings). Sửa cấu hình chạy ở mọi môi trường qua `PlatformServices.authorize`
  (quyền theo role, Spec 065/087) và ghi audit như ở `local`/`test`/`demo`.
- Bỏ mã lỗi `demo_configuration_only` khỏi API và FE (FE xử lý 403 cấu hình như thiếu quyền thường).
- `DEMO_FEATURE_ENVIRONMENTS` giữ cho dev identity (người mẫu): chỉ `local`/`test`/`demo`.

### §10 Dev identity ở production

Đã có và giữ: `create_app()` từ chối khởi động khi `CAI_DEV_IDENTITY=1` ở `production`
(`test_dev_identity_refused_outside_local`); `/auth/dev-personas` trả 404 khi tắt; bản build web sản phẩm không có người
mẫu test (`identities.test.ts`). Không đổi gì, chỉ ghi lại để check B5 có bằng chứng.

## Phạm vi file/module

- BE: `backend/api/auth.py`, `backend/api/me_sessions.py` (mới), `backend/api/request_guard.py` (mới, middleware §5–§7
  phần in-process), `backend/task_services/auth.py`, `backend/task_services/sessions.py` (mới),
  `backend/persistence/rate_limits.py` (mới), `backend/persistence/queue.py`, `backend/runtime_config.py`, migration mới,
  các service cấu hình (§9), `backend/tests/route_authorization.py`, `backend/tests/rls_system_scopes.py`.
- FE: `apps/web/src/components/settings/` (mục sessions), `apps/web/src/api/client.ts`, i18n vi/en.
- Tài liệu: `docs/implementation/platform-core.md`, `docs/development.md`, `.env.example`.

## Dependency và contract

- API phiên theo Spec 140 §9 (bước 8 dùng). Mã lỗi mới: `session_not_found`, `no_current_session`, `csrf_rejected`,
  `rate_limited`, `signup_rate_limited`, `org_request_limit_reached`. Bỏ: `demo_configuration_only`.
- Env mới: `CAI_SESSION_IDLE_SECONDS`, `CAI_TRUSTED_PROXY_HOPS`, `CAI_ALLOWED_ORIGINS`, `CAI_SIGNIN_START_PER_10_MIN`,
  `CAI_SIGNUP_PER_IP_PER_DAY`, `CAI_ORG_REQUESTS_PER_HOUR`, `CAI_WRITES_PER_MINUTE`. Giá trị sai → từ chối khởi động
  (ADR 007).
- Bước 2: đặt `CAI_TRUSTED_PROXY_HOPS` trên AWS; đổi `Permissions-Policy` để có `microphone=(self)`.

## Thứ tự làm (mỗi phần một PR)

1. §9 + spec này: sửa cấu hình ở production theo quyền.
2. §1–§6, §8: phiên, trang Phiên đăng nhập, CSRF, header.
3. §7: giới hạn tần suất và giới hạn theo tenant (B7).

## Acceptance criteria

1. Ở `CAI_ENV=production`, admin của org tạo/tắt/bật agent, sửa role, bật/tắt connector được; người thiếu quyền nhận 403
   `forbidden`; có audit. Không còn mã `demo_configuration_only`.
2. `GET /me/sessions` chỉ trả phiên của chính người gọi, đánh dấu đúng phiên hiện tại; người khác (kể cả admin cùng org)
   thu hồi phiên không thuộc mình → 404. Thu hồi xong, cookie của phiên đó bị 401 ở request kế tiếp.
3. Phiên không dùng quá `CAI_SESSION_IDLE_SECONDS` → 401; dùng trong ngưỡng thì `last_seen_at` được kéo dài (tối đa 5 phút
   một lần ghi).
4. POST có `Sec-Fetch-Site: cross-site` hoặc `same-site` → 403 `csrf_rejected` trước khi chạm handler (không có thay đổi
   dữ liệu); `same-origin` → bình thường; không có Fetch Metadata mà `Origin` lạ → 403.
5. Mọi response API có `nosniff`, `X-Frame-Options: DENY`, CSP `frame-ancestors 'none'` (trừ route tự đặt CSP), `no-store`.
6. Vượt giới hạn → 429 đúng mã, có `Retry-After`; giới hạn bền đếm chung qua hai app instance (test hai engine).
7. Trang Phiên đăng nhập: liệt kê, đăng xuất một phiên, đăng xuất mọi thiết bị khác hoạt động trong trình duyệt thật
   (`@ns:ST-5`).

## Verification

Điền khi xong từng PR: lệnh đã chạy, kết quả, ảnh browser pass.

- PR 1 (§9, #262): `test:api` + `test:db` pass (trừ test debate cũng hỏng trên main), `npm test` + build pass; browser
  pass: admin lưu Template, người thiếu quyền thấy trạng thái chỉ đọc / chưa có quyền
  (`/mnt/project-files/reviews/spec-112-config-browser-pass/`).
- PR 2 (§1–§6, §8): `test:api` + `test:db` pass (trừ `test_blob_storage_flow`, chỉ nhiễu khi chạy song song, chạy riêng
  pass); `test_sessions.py`, `test_request_guard.py`, `test_client_ip.py`, cross-org cho ba route mới; `npm test` +
  build pass; Playwright `sessions.spec.ts` (`@ns:ST-5`, có quét axe trang và hộp thoại) cùng `a11y`, `ux-errors`,
  `ux-navigation`, `library`, `connect-card` pass dưới middleware CSRF/header mới
  (`/mnt/project-files/reviews/spec-112-sessions-browser-pass/`).
- PR 3 (§7, B7): `test:api` (2879 pass) + `test:db` (1551 pass) không lỗi; `test_rate_limits.py` (12 test, gồm hai lần gửi
  đồng thời tranh suất cuối: bỏ khóa advisory thì fail 4/4 lần), `test_request_guard.py`; `npm test` + typecheck + build
  pass; toàn bộ Playwright (51 pass, 4 bỏ qua là hành trình chưa có) với giới hạn mặc định của production, gồm
  `rate-limits.spec.ts` (giao việc khi tenant hết suất, đăng nhập bị chặn vi/en, tạo tổ chức khi mạng hết suất; axe sạch)
  (`/mnt/project-files/reviews/spec-112-rate-limits-browser-pass/`).

## Kết quả review

Chưa có.
