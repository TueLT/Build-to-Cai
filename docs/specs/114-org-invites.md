# SPEC 114 — Lời mời vào tổ chức: mời qua email hoặc bằng link, nhận bằng đăng nhập Google

- Trạng thái: **Approved** — quyết định theo phê duyệt thường trực của owner ngày 21/10/2026 (plan production, bước 3;
  hàng north-star AD-2; check B5 cho phần cô lập tenant).
- Issue/PR: bổ sung khi mở PR
- Owner và nhóm phối hợp: BE (API, email), FE (tab Quản trị › Lời mời, trang `/invite`), vận hành (`CAI_APP_BASE_URL`)
- Người/ngày phê duyệt: owner (Project Lead), phê duyệt thường trực 21/10/2026 ("Approve everything for me while executing
  the plan")
- Nền: [Spec 057](057-google-sign-in-and-meetings.md) (đăng nhập Google, email Google ↔ người), [Spec 061](061-template-config-editor.md)
  §3 (thêm người), [Spec 087](087-template-definitions-and-spaces.md) (org gốc, space, hàng rào cứng),
  [Spec 098](098-self-serve-org-signup.md) (tự đăng ký org, cookie `cai_signup`), [Spec 102](102-email-port-and-outbox.md)
  (outbox email, mẫu `invite`), [Spec 110](110-row-level-security-and-tenant-isolation.md) (RLS),
  [Spec 112](112-sign-in-sessions-and-request-hardening.md) (phiên, giới hạn tần suất)

## Bối cảnh

Quản trị viên chỉ đưa được người vào cAI bằng cách tự gõ email Google của họ vào màn Thành viên (Spec 061) rồi bảo họ đăng
nhập. Không có lời mời: người được thêm không nhận được gì, quản trị viên phải biết trước đúng email Google, và không mời
được thẳng vào một space. Người chỉ có quyền quản trị (`admin.view`) còn không vào được màn Thành viên. Plan production
AD-2: "Quản trị viên mời người bằng email hoặc link, chọn role và space; người được mời đăng nhập Google và vào thẳng chỗ
được mời."

## Nghiên cứu

- Slack, *Invite new members to your workspace*: mời qua email hoặc chia sẻ link mời; link có hạn, quản trị viên tắt được
  link; lời mời qua email hiện trong danh sách đang chờ, thu hồi hay gửi lại được.
  <https://slack.com/help/articles/201330256>
- OWASP, *Information exposure through query strings in URL*: token trong query string lọt vào log máy chủ, lịch sử trình
  duyệt và header `Referer`; dữ liệu nhạy cảm không đặt trong URL.
  <https://owasp.org/www-community/vulnerabilities/Information_exposure_through_query_strings_in_url>
- *Invite System Low-Level Design* (techinterview.org): token ngẫu nhiên đủ dài, chỉ lưu hash; lời mời một lần; nhận lời mời
  trong một transaction có khóa dòng để hai người bấm cùng lúc chỉ một người nhận được.
  <https://www.techinterview.org/post/3233468618/lld-invite-system/>
- *Tenant-bound magic links for SaaS invites* (dev.to): link mời gắn với đúng một tenant và đúng một email; hết hạn ngắn;
  không cho dùng lại; kiểm tra email của tài khoản khi nhận.
  <https://dev.to/sophiax99/tenant-bound-magic-links-for-saas-invites-5g84>
- OWASP, *Multi-Tenant Security Cheat Sheet*: mọi truy vấn gắn tenant, không tin tenant do client gửi.
  <https://cheatsheetseries.owasp.org/cheatsheets/Multi_Tenant_Security_Cheat_Sheet.html>

Rút ra: hai kiểu lời mời (email gắn đúng người, link chia sẻ), một lần, có hạn, thu hồi được; token chỉ lưu hash và không đi
trong URL gửi lên server; nhận lời mời là một transaction khóa dòng; tenant lấy từ lời mời trên server.

## Mục tiêu

1. Quản trị viên org gốc mời một người qua email (cAI gửi email; chỉ tài khoản Google có đúng email đó nhận được) hoặc bằng
   link (gửi qua Zalo, Messenger…; ai đăng nhập Google bằng tài khoản chưa thuộc tổ chức nào cũng nhận được, một lần).
2. Lời mời mang role ở org gốc, và tùy chọn một space với role trong space. Người nhận vào thẳng space đó.
3. Lời mời một lần, hết hạn sau 7 ngày, thu hồi được; quản trị viên thấy lời mời đang chờ và ai đã nhận.
4. Người được mời mở link, thấy ai mời vào đâu với role gì, đăng nhập Google, bấm nhận, vào cAI ngay.

## Ngoài phạm vi

- Link nhiều lần dùng (link "ai có cũng vào được"), gửi lại email, đổi role của lời mời đang chờ: mời lại là đủ.
- Một lời mời vào nhiều space.
- Mời người đã có tài khoản cAI ở tổ chức khác: email Google là duy nhất trên cAI (Spec 057), nên người đó phải dùng tài
  khoản Google khác.
- Lời mời từ trong space: người và email Google thuộc org gốc (Spec 087 §7).
- Tuân thủ pháp lý (đồng ý nhận email…): owner hoãn ngày 22/10/2026.

## Quyết định

Mọi quyết định dưới đây theo phê duyệt thường trực của owner ngày 21/10/2026.

### 1. Hai kiểu lời mời

| | Qua email | Bằng link |
|---|---|---|
| Ai nhận được | Tài khoản Google có đúng email được mời | Tài khoản Google bất kỳ chưa thuộc tổ chức nào |
| cAI gửi gì | Email mẫu `invite` qua outbox (Spec 102), có link | Không gửi; quản trị viên sao chép link |
| Link hiện cho admin | Một lần, sau khi tạo | Một lần, sau khi tạo |

Cả hai một lần, hết hạn sau 7 ngày (`INVITE_TTL_SECONDS`). Mỗi email chỉ có một lời mời đang chờ trong một org: mời lại
cùng email thì lời mời cũ bị thu hồi (chỉ mục unique một phần trên `status = 'pending'`). Tối đa 50 lời mời đang chờ mỗi org
(`INVITES_PENDING_LIMIT`, 409 `invite_limit_reached`). Email đã thuộc một người ở bất kỳ org nào → 409
`google_email_taken` ngay khi mời.

### 2. Token và link

- Token `secrets.token_urlsafe(32)`; bảng `org_invites` chỉ giữ SHA-256 (`token_hash`). Xuất dữ liệu org (Spec 113) bỏ cột
  này.
- Link `<CAI_APP_BASE_URL>/invite#<token>`. Token nằm sau `#` nên trình duyệt không gửi nó lên server: không vào log của
  web, ALB hay API, không vào `Referer`.
- Trang `/invite` cất token vào `sessionStorage` (`cai.invite.token`) rồi xóa `#` khỏi thanh địa chỉ, để còn token sau vòng
  đăng nhập Google. Xem trước và nhận lời mời là `POST` với token trong thân JSON.
- Sai token, lời mời đã dùng, đã thu hồi hay hết hạn: cùng 404 `invite_invalid`, không phân biệt.

### 3. Nhận lời mời

```mermaid
sequenceDiagram
    participant B as Trình duyệt người được mời
    participant W as Web /invite
    participant A as API
    participant G as Google
    participant D as Postgres
    B->>W: mở /invite + token sau dấu thăng
    W->>W: cất token vào sessionStorage, xóa phần sau dấu thăng
    W->>A: POST /auth/signup/invites/preview, token trong thân JSON
    A->>D: tìm lời mời theo hash (system scope), rồi bind org của lời mời
    A-->>W: tổ chức, người mời, space, role, email đã che, hạn
    B->>A: GET /auth/google/start?next=/invite
    A->>G: OIDC
    G-->>A: callback
    A-->>B: tài khoản chưa liên kết: cookie cai_signup, về /invite
    W->>A: POST /auth/signup/invites/accept, token trong thân JSON
    A->>D: một transaction (các bước ở dưới)
    A-->>B: cookie cai_session, next = /
```

- Callback Google: khi `next` là `/invite`, tài khoản chưa liên kết luôn được cookie `cai_signup` (kể cả khi tắt tự đăng ký,
  `CAI_SIGNUP_DAILY_LIMIT=0`) và về `/invite`. Tài khoản đã thuộc một tổ chức đăng nhập bình thường rồi về
  `/invite?account=member`: trang báo không nhận được lời mời bằng tài khoản này và cho chọn tài khoản khác.
- Nhận lời mời, một transaction:
  1. `lock_org` org gốc, khóa dòng lời mời (`FOR UPDATE`), kiểm lại còn đang chờ và chưa hết hạn.
  2. Lời mời qua email: email Google của tài khoản phải trùng (409 `invite_email_mismatch`, trả email đã che).
  3. Tài khoản Google (email và `sub`) chưa thuộc ai ở bất kỳ org nào (409 `google_email_taken`).
  4. Tạo người ở org gốc với role của lời mời: Template version mới (`append_people_version`), như thêm người ở Spec 061.
     Mã người `user-<phần trước @ của email>`, trùng thì thêm `-2`, `-3`…, duy nhất trên mọi org.
  5. Liên kết email Google và `sub` với người đó.
  6. Có space: kiểm hàng rào cứng của Spec 087 (người quản lý space ở org cha không vào space), khóa space, thêm người với
     role trong space, version mới của space; agent có người giữ `supervisor_role` thì bật lên.
  7. Đánh dấu đã nhận, audit `invite.accepted` ở org gốc (và ở space).
  8. Sau commit: phiên `cai_session` như lần đăng nhập đầu, `next = /`.
- Role hay space trong lời mời đã bị gỡ khỏi Template: 409 `invite_outdated`, cả transaction rollback; quản trị viên mời lại.
- Hai người bấm nhận cùng một link cùng lúc: khóa dòng làm người thứ hai thấy lời mời đã dùng (404).

### 4. Quyền

- Xem, tạo, thu hồi: `role.manage` trên org gốc (như thêm người). Lời mời có space cần thêm `space.manage` (như đổi người của
  space, Spec 087 §6). Mỗi thao tác bind digest của payload; audit `invite.created`, `invite.revoked`.
- Trong space: 409 `template_managed_by_parent`.
- Role cấp `space.manage` không đi cùng việc vào space (Spec 087 Q2): form tắt các role đó khi đã chọn space, server cũng từ
  chối.
- Bảng `org_invites` có RLS theo org (`enable_org_rls`). Ba chỗ chạy trong system scope, có lý do ghi ở
  `backend/tests/rls_system_scopes.py`: tìm lời mời theo token trước khi biết org; kiểm email Google đã liên kết ở tenant
  khác; kiểm mã người chưa dùng ở tenant nào.

### 5. Màn quản trị

Tab "Lời mời" ở trang Quản trị, sau tab Spaces. Không đặt ở màn Thành viên vì người chỉ có `admin.view` chỉ vào được các
trang quản trị (`ADMIN_ALLOWED_PATHS`). Tab có:

- Nút "Mời người": chọn qua email hoặc bằng link, email, space (có đúng một space thì chọn sẵn), role trong space, role ở tổ
  chức. Sau khi tạo: link hiện một lần với nút Sao chép, kèm hạn và lời nhắc chỉ gửi cho đúng người.
- Lời mời đang chờ (cả đã hết hạn) với nút Thu hồi (đã hết hạn thì "Xóa").
- Gần đây (30 ngày): ai đã nhận lời mời nào, lúc nào; lời mời đã thu hồi.
- Thiếu `role.manage`, hoặc đang ở trong space: một dòng giải thích thay cho băng lỗi đỏ.

### 6. Email và địa chỉ web

- Link trong email dùng `app_base_url()` chung với thông báo ngoài app (Spec 168): `CAI_APP_BASE_URL` (Terraform đã đặt),
  không đặt thì origin của `CAI_GOOGLE_SIGNIN_REDIRECT_URI` (cùng origin với web), không có nữa thì `http://localhost:5173`;
  ngoài local/test phải là https, sai dạng thì từ chối khởi động. Lời mời bằng link dùng origin của chính web. Không bao giờ
  lấy địa chỉ từ header `Host`. (Bản đầu của spec này có 503 `invite_email_unconfigured` khi production thiếu biến; bỏ khi
  merge sau #288 vì địa chỉ luôn có.)
- Email theo ngôn ngữ của người mời (vi/en), mẫu `invite` có sẵn từ Spec 102; `dedupe_key = invite:<invite_id>`.
- Gửi lại cùng `Idempotency-Key` trả lại lời mời đã tạo, `accept_path` là null (không lưu token để trả lại).

## Phạm vi file/module

- `backend/migrations/versions/<số>_org_invites.py`, `backend/persistence/schema.py`: bảng `org_invites`, RLS.
- `backend/task_services/invites.py`: `InviteServices` (xem, tạo, thu hồi), `InviteAcceptance` (xem trước, nhận).
- `backend/api/invites.py`, `backend/api/schemas/invites.py`, `backend/api/main.py`: route quản trị
  `/api/v1/admin/invites` và route công khai `/api/v1/auth/signup/invites/{preview,accept}`.
- `backend/task_services/auth.py`: nhánh `/invite` của callback Google.
- `backend/runtime_config.py`: `CAI_APP_BASE_URL`, `INVITE_TTL_SECONDS`, `INVITES_PENDING_LIMIT`.
- `backend/persistence/org_export.py`: bỏ `token_hash` khỏi bản xuất.
- `backend/tests/route_authorization.py`, `backend/tests/rls_system_scopes.py`: bảng quyền route, lý do system scope.
- `apps/web/src/components/auth/InviteView.tsx`, `apps/web/src/App.tsx`: trang `/invite`.
- `apps/web/src/components/workspace/InvitesTab.tsx`, `AdminView.tsx`: tab Lời mời.
- `apps/web/src/api/client.ts`, `schema.d.ts`, `contracts/openapi.json`, `apps/web/src/i18n/locales/{vi,en}.ts`.

## Dependency và contract

- Route quản trị: `GET /api/v1/admin/invites` (`InvitePage`: lời mời, lựa chọn role/space cho form, giới hạn);
  `POST` (`CreateInviteCommand` → 201 `InviteCreated`, cần `Idempotency-Key`); `DELETE /{invite_id}` (cần
  `Idempotency-Key`).
- Route công khai: `POST /api/v1/auth/signup/invites/preview` và `/accept`, thân `{"token": "…"}`. Nằm dưới
  `/api/v1/auth/signup` để trình duyệt gửi kèm cookie `cai_signup`. `accept` đặt `cai_session`, xóa `cai_signup`,
  `Cache-Control: no-store`. Cả hai chịu giới hạn tần suất chung của route công khai (Spec 112).
- Mã lỗi: `invite_invalid` 404, `invite_email_mismatch` 409, `google_email_taken` 409, `invite_outdated` 409,
  `invite_limit_reached` 409, `template_managed_by_parent` 409, `invite_email_unconfigured` 503, `signup_ticket_invalid`
  401.

## Acceptance criteria

- Quản trị viên tạo link mời vào một space; người khác mở link ở trình duyệt khác, đăng nhập Google, nhận lời mời và vào
  thẳng space với đúng role; `GET /auth/memberships` chỉ có space đó.
- Link chỉ dùng được một lần; không request nào mang token trong URL.
- Lời mời qua email đi vào outbox; chỉ tài khoản Google đúng email nhận được; tài khoản khác thấy báo sai email.
- Thu hồi, hết hạn, đã dùng đều trả 404 như nhau; mời lại cùng email thu hồi lời mời cũ.
- Thiếu `role.manage` → 403; mời vào space thiếu `space.manage` → 403; trong space → 409.
- Tài khoản Google đã thuộc một tổ chức không nhận được lời mời; role/space đã gỡ → 409 và không tạo gì.
- Hai lần nhận cùng lúc: đúng một lần thành công.

## Verification

- `backend/tests/integration/test_invites.py` (5 test, tag B5): link vào space; email và ràng buộc email; quyền, kiểm tra
  đầu vào, mời lại, thu hồi, hết hạn; nhận lời mời cần tài khoản mới chưa liên kết (401, `account=member`, email đã dùng,
  `invite_outdated` rollback); hai lần nhận đồng thời. Kiểm đột biến: tắt kiểm email, tắt nhánh `/invite` của callback thì
  test đỏ.
- Bảng quyền route và test phủ route, chính sách RLS và system scope, migration, xuất dữ liệu org, đăng nhập Google, tự đăng
  ký, cô lập tenant: chạy lại, xanh.
- Vitest: `InviteView.test.tsx` (5), `InvitesTab.test.tsx` (2), cùng `AdminView`, `SpacesTab`, i18n.
- Playwright `tests/e2e/invites.spec.ts` (2, `@ns:AD-2`, `@goal:B5`): luồng link vào space với Google giả của E2E (luồng OIDC
  thật của API), kiểm axe, kiểm token không nằm trong URL nào, link dùng lần hai bị từ chối, tab Gần đây hiện người đã nhận;
  lời mời qua email hiện trong danh sách đang chờ và thu hồi được. Ảnh chụp:
  `/mnt/project-files/reviews/spec-114-invites-browser-pass/`.

## Khoảng trống đã biết

- Người đã bị tắt vẫn giữ dòng `google_identities`, nên không mời lại được email đó cho đến khi gỡ email khỏi người cũ ở màn
  Thành viên.
- Một lời mời chỉ vào một space; không có link nhiều lần dùng; không gửi lại email (mời lại cùng email là đủ).
- Link trong email lấy từ `app_base_url()`: không đặt `CAI_APP_BASE_URL` thì dùng origin của
  `CAI_GOOGLE_SIGNIN_REDIRECT_URI`, nên VPS không cần thêm biến (owner-actions bước 3 không còn việc).

## Kết quả review

Bổ sung khi PR được review.
