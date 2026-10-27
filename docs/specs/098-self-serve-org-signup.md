# SPEC 098 — Tự đăng ký org cho admin mới, giới hạn mỗi ngày

- Trạng thái: **Approved** 20/10/2026 ("Approve, build then merge"); đã viết code.
- Issue/PR: PR #236
- Owner và nhóm phối hợp: BE (đăng nhập Google, tạo org), FE (màn đăng nhập, màn tạo tổ chức)
- Người/ngày phê duyệt: owner (Project Lead), 20/10/2026
- Bước trong Scope: bước 4 (Template, member, assignment); nối tiếp [Spec 089](089-new-org-admin-onboarding.md) (org mới
  với Template khởi đầu và trợ lý quản trị), mở phần "đăng ký tự phục vụ" mà Spec 089 để ngoài phạm vi.
- Quyết định nền: [Spec 057](057-google-sign-in-and-meetings.md) (đăng nhập Google, phiên cookie, mời kết nối Calendar
  sau đăng nhập), [Spec 087](087-template-definitions-and-spaces.md) và
  [ADR 016](../decisions/016-template-definitions-and-child-orgs.md) (org gốc, `principals` theo org).
- Nghiên cứu: `/mnt/project-files/architecture/admin-onboarding-research.md` (mô hình onboarding admin của Slack, Google
  Workspace, Claude Enterprise, WorkOS, Auth0, Clerk, Stytch; nguồn trích dẫn).

Đường dẫn code tính từ gốc repo, đối chiếu trên `main` tại `67529ee`.

## Bối cảnh

Owner (20/10/2026): "currently we dont have admin sign up, only sign in. I want to create admin sign up (or anything to
onboard admins) … for the end users, they will be configured by the admin and cannot sign up themselves."

Hiện nay:

- **Chỉ tạo org được bằng lệnh** `npm run org:create` (`backend/template/cli.py:156`), tức là cần shell trên máy chủ.
- **Đăng nhập không tạo ai.** Google sign-in chỉ khớp `sub` đã lưu hoặc email admin đã liên kết; không khớp →
  `/login?error=google_not_linked` (`backend/task_services/auth.py:219-221`, `_match` ở `:230-252`).
- **Người dùng cuối đã đúng ý owner:** admin thêm người ở Template › People (`backend/api/template_config.py:79`) và gắn
  email Google ở Thành viên (`PUT /members/{id}/google-identity`, `backend/api/v1.py:803`, cần `role.manage`).
- Một email Google thuộc đúng một người ở một org gốc trong cả deployment (`backend/persistence/schema.py:1371`).

## Quyết định của owner (20/10/2026)

1. **Ai cũng tự đăng ký được, không cần duyệt**, "limit to 1 per day so i dont get abused", rồi đổi thành 5
   ("Change limit to 5 per day") và cuối cùng **20 org mỗi ngày** ("Then up the limit to 20"). Owner đã cân nhắc rồi
   bỏ hai phương án: chỉ người vận hành tạo org, và tự đăng ký có owner duyệt.
2. Người dùng cuối không tự đăng ký; admin của org thêm họ (giữ nguyên hiện nay).

Mặc định thread chọn (owner có thể đổi khi duyệt spec):

- "20 per day" = tối đa **20 org tự đăng ký mỗi ngày trên cả deployment**, ngày tính theo giờ Việt Nam
  (`Asia/Ho_Chi_Minh`). Giới hạn theo từng người không chặn được lạm dụng vì ai cũng tạo được nhiều Gmail; mỗi tài khoản
  Google vốn chỉ thuộc một org (email duy nhất).
- Con số nằm trong cấu hình deployment (`CAI_SIGNUP_DAILY_LIMIT`, mặc định `20`; `0` tắt tự đăng ký).
- Org tự đăng ký luôn khởi đầu bằng Template khởi đầu (`templates/starter`, Spec 089). Org tạo bằng `npm run org:create`
  không tính vào giới hạn.

## Cách ngành làm

Chi tiết và nguồn ở file nghiên cứu. Tóm tắt:

- **Người tạo là chủ đầu tiên.** Slack: "You can become a primary owner by creating your own workspace"
  (https://slack.com/help/articles/360038161033). Stytch: member tạo org qua discovery "will automatically be granted the
  `stytch_admin` Role" (https://stytch.com/docs/api-reference/b2b/frontend-sdks/react/methods/discovery/create-organization-via-discovery.md).
- **Xác minh email trước khi tạo org** (hướng dẫn cộng đồng Auth0,
  https://community.auth0.com/t/auth0-b2b-saas-multi-tenant-organizations-self-service-signup-support/197631). Google
  sign-in của cAI đã bắt buộc `email_verified`.
- **Người dùng cuối do admin mời/thêm:** "Admins explicitly invite teammates, assign roles, and control access"
  (https://workos.com/blog/b2b-saas-onboarding-organizations-users).

## Mục tiêu

1. Một người có tài khoản Google chưa thuộc org nào **tự tạo org** ngay sau khi đăng nhập Google và trở thành admin
   (`org-admin`) của org đó.
2. Org mới chạy Template khởi đầu; admin vào thẳng thẻ "Dựng tổ chức của bạn" (Spec 089), như admin tạo bằng lệnh.
3. Cả deployment tạo tối đa `CAI_SIGNUP_DAILY_LIMIT` org tự đăng ký mỗi ngày; hết suất thì báo thử lại ngày mai.
4. Người dùng cuối vẫn không tự đăng ký được: form chỉ tạo **org mới**, không cho vào org có sẵn.

## Ngoài phạm vi

- Duyệt yêu cầu, vai trò người vận hành nền tảng, quyền cấp deployment.
- Gửi email; captcha; giới hạn theo IP.
- Giới hạn mức dùng model hay dung lượng của từng org (org tự đăng ký dùng chung khóa model của deployment).
- Chọn Template khác, xóa/tắt org, chuyển chủ org, tự nhận người theo tên miền email, SSO doanh nghiệp, SCIM, thanh toán.

## Thiết kế

```mermaid
sequenceDiagram
  actor U as Người mới
  participant W as Web cAI
  participant A as API cAI
  participant G as Google
  U->>W: Đăng nhập bằng Google
  W->>G: openid email profile
  G-->>A: ID token đã xác minh
  A->>A: Không khớp người nào
  A-->>W: Cookie cai_signup, chuyển tới /signup
  U->>A: Tạo tổ chức: tên org, tên của bạn
  A->>A: Khóa, đếm org tự đăng ký hôm nay
  alt Còn suất
    A->>A: Tạo org từ starter, admin là người này, liên kết email và sub
    A-->>W: Phiên mới, mời kết nối Calendar như lần đăng nhập đầu
  else Hết suất
    A-->>W: Hôm nay đã đủ, thử lại ngày mai
  end
```

### 1. Đăng nhập: tài khoản chưa thuộc org nào

- Trong `callback` (`backend/task_services/auth.py:219-221`), khi `_match` trả `None` **vì không có email liên kết**
  (`google_account_not_linked`) và `CAI_SIGNUP_DAILY_LIMIT` > 0: đặt cookie `cai_signup` rồi chuyển tới `/signup`. Các lý do
  khác (`google_sub_mismatch`, `google_identity_changed`, `principal_disabled`) và trường hợp giới hạn `0` giữ
  `google_not_linked` như cũ.
- `cai_signup`: httpOnly, `SameSite=Lax`, `Secure` khi `CAI_ENV` khác `local`, hạn 30 phút, `Path=/api/v1/auth/signup` (chỉ
  gửi tới hai route §2–§3); nội dung `{sub, email, name, exp}` ký HMAC-SHA256 bằng `CAI_SESSION_SECRET` (tách miền với
  hash phiên). Chưa tạo phiên, chưa chạy bước kết nối Calendar.

### 2. Màn tạo tổ chức (`/signup`)

- Đọc `GET /api/v1/auth/signup` (cookie `cai_signup`). Không có cookie hợp lệ → `/login?error=signup_expired` (báo đăng
  nhập Google lại); tự đăng ký tắt → `/login?error=google_not_linked`.
- Dòng giải thích: "Tài khoản Google này chưa thuộc tổ chức nào. Nếu tổ chức của bạn đã dùng cAI, nhờ quản trị viên thêm
  email của bạn. Hoặc tạo tổ chức mới, bạn sẽ là quản trị viên."
- Form **Tạo tổ chức**: tên tổ chức (1–80 ký tự), tên của bạn (điền sẵn từ Google, 1–80). Nút Tạo.
- Hết suất trong ngày (biết trước qua `GET`, hoặc lúc gửi): form khóa, dòng "Hôm nay cAI đã nhận đủ tổ chức mới. Vui lòng
  thử lại vào ngày mai."

### 3. Tạo org

- Lõi của `_create_org` (`backend/template/cli.py:156`) tách thành service dùng chung (ví dụ
  `backend/template/org_create.py`); CLI `org:create` gọi lại service đó, hành vi không đổi.
- `POST /api/v1/auth/signup/orgs`:
  - Một transaction giữ `pg_advisory_xact_lock` một khóa cố định tới khi org mới đã commit, rồi đếm org gốc có
    `created_by = 'self-signup'` và `created_at` trong ngày hiện tại theo `Asia/Ho_Chi_Minh` (`orgs`,
    `backend/persistence/schema.py:172`). Đủ giới hạn → 429 `signup_limit_reached` (audit `org.self_signup` deny).
  - Email trong cookie chưa gán cho ai (`google_email_taken` → 409, ví dụ khi admin của một org vừa thêm email này).
  - `org_id` = `org-` + slug của tên org (ASCII, bỏ dấu tiếng Việt), thêm `-2`, `-3`… nếu trùng; `principal_id` của admin
    = `user-` + slug + `-admin` theo cùng quy tắc.
  - Seed Template khởi đầu cho org mới (`created_by = 'self-signup'`), admin giữ `org-admin`, liên kết email **và `sub`**
    Google trong cùng transaction của seed (`TemplateStore.seed(in_transaction=…)`): trùng email/`sub` lúc ghi → rollback
    cả org, 409.
  - Audit `org.self_signup` dưới org mới (email đã che một phần như `auth.signin_denied`).
  - Template khởi đầu discover tool MCP (`google-personal`) trước khi khóa; MCP server không trả lời → 503
    `signup_unavailable`.
- Thành công: xóa `cai_signup`, tạo phiên `cai_session` như `callback` (`_new_session`), trả `next`: URL đồng ý của Google
  từ `ConnectorServices.chain_link_after_signin` nếu org bật tài khoản cá nhân, nếu không thì `/overview`. (Sửa bởi
  [Spec 174](174-google-sign-in-only-signs-in.md): luôn `/overview`.) Người mới vì vậy
  đi đúng đường của một lần đăng nhập đầu.

### 4. Ảnh hưởng tới Google

- Bước §1 chỉ xin `openid email profile` (scope không nhạy cảm), nên người chỉ ghé `/signup` không tính vào trần 100 người
  của app Google chưa xác minh. Mỗi org tạo xong rồi kết nối Drive/Calendar tốn một suất của trần đó; với giới hạn 20 org
  mỗi ngày, trần còn 90 suất (20/10) có thể hết sau 5 ngày đủ suất, chưa tính người dùng cuối; sau đó người mới vẫn
  đăng nhập và tạo org được nhưng không kết nối được Drive/Calendar. Muốn quá trần phải
  xác minh app Google (ghi chú, không làm ở spec này).

## Phạm vi file/module

- BE: `backend/runtime_config.py` (`CAI_SIGNUP_DAILY_LIMIT`, kiểm lúc khởi động ở `backend/api/main.py`),
  `backend/template/cli.py`, `backend/template/org_create.py` (mới), `backend/template/store.py` (`seed(in_transaction=…)`),
  `backend/task_services/auth.py` (cookie ký), `backend/task_services/signup.py` (mới), `backend/api/auth.py` +
  `backend/api/schemas/auth.py` (hai route mới).
- FE: `apps/web/src/components/auth/LoginView.tsx`, `apps/web/src/components/auth/SignupView.tsx` (mới),
  `apps/web/src/App.tsx` (route `/signup`), `apps/web/src/api/*`, `apps/web/src/i18n/locales/{vi,en}.ts`.
- Test: `backend/tests/route_authorization.py`, unit/integration mới cho §1–§3, test FE cho `/signup`.
- Tài liệu: `.env.example`, `docs/development.md`, `contracts/openapi.json` (sinh lại).
- Không cần migration: đếm theo `orgs.created_by` và `orgs.created_at` có sẵn.

## Dependency và contract

| Method, path | Xác thực | Kết quả |
| --- | --- | --- |
| `GET /api/v1/auth/signup` | cookie `cai_signup` | `{email, display_name, available: bool}`; 401 `signup_ticket_invalid` khi thiếu/hết hạn/sai chữ ký; 404 `signup_disabled` khi giới hạn `0` hoặc chưa cấu hình đăng nhập Google |
| `POST /api/v1/auth/signup/orgs` | cookie `cai_signup`, `Idempotency-Key` | 201 `{org_id, next}` + `Set-Cookie: cai_session`; 429 `signup_limit_reached`; 409 `google_email_taken`; 401; 404 như trên; 503 `signup_unavailable` |

- Hai route vào `PUBLIC_ROUTES` của `backend/tests/route_authorization.py` với lý do: danh tính là cookie ký từ ID token
  Google đã xác minh, chưa có phiên hay dữ liệu org nào để kiểm grant; tạo org ghi audit như `auth.signed_in`. Sau khi org
  tồn tại, mọi quyền của admin sinh từ Template khởi đầu như org tạo bằng lệnh.
- Không đổi contract route hiện có. `google_not_linked` vẫn dùng khi giới hạn `0` hoặc vì lý do khác §1.

## Acceptance criteria

1. `CAI_SIGNUP_DAILY_LIMIT=0`: tài khoản Google lạ vẫn thấy `google_not_linked`; hai route `/signup` trả 404.
2. Mặc định (`20`): tài khoản Google lạ đăng nhập → `/signup`; chưa có phiên `cai_session`, chưa chuyển tới màn đồng ý
   Drive/Calendar.
3. Tạo org hợp lệ → org gốc mới chạy Template khởi đầu v1 (`created_by = 'self-signup'`), người này giữ `org-admin`, email
   và `sub` đã liên kết, có phiên; lần đăng nhập Google sau vào thẳng org đó và thấy thẻ "Dựng tổ chức của bạn".
4. Org tự đăng ký thứ 21 trong cùng ngày (giờ Việt Nam), kể cả khi nhiều yêu cầu gửi cùng lúc → đúng 20 org được tạo
   trong ngày, yêu cầu còn lại nhận 429 `signup_limit_reached` và màn `/signup` hiện thông báo ngày mai. Sang ngày mới tạo được.
5. `npm run org:create` không bị giới hạn và không làm giảm suất trong ngày.
6. Cookie `cai_signup` sửa tay, hết hạn hoặc ký bằng secret khác → 401; email đã liên kết với người khác → 409.
7. Form không cho vào org có sẵn: không có trường chọn org, và route chỉ tạo org mới.
8. Test route-coverage và test hiện có của `org:create` vẫn qua.

## Verification

Đã chạy 20/10/2026 trên nhánh đã merge `main` (cloud, PostgreSQL 16 + pgvector):

- `npm run build`: qua. `npm test`: 912 test qua (có `SignupView.test.tsx`, `LoginView.test.tsx`).
- `npm run test:api`: 2523 qua (có `tests/unit/test_signup_ticket.py`: cookie ký, giả mạo, hết hạn, secret khác, slug,
  mốc đầu ngày giờ Việt Nam, cấu hình; route table).
- `npm run test:db`: 1046 qua, 3 lỗi: `test_debate_flow::test_tree_budget_mid_debate…` lỗi y hệt trên `main`;
  `test_meeting_flow` và `test_tool_error_boundary_flow` lỗi khi chạy song song, chạy riêng thì qua (lần chạy trước đó,
  `test_queue::test_parallel_claims_never_exceed_cap` cũng lỗi trên `main`). `tests/integration/test_self_signup.py` (3 test)
  qua: tài khoản lạ → `/signup` → org mới, `org-admin`, email + `sub`, phiên, mời kết nối Google, đăng nhập lại vào thẳng
  org; 4 yêu cầu song song với giới hạn 2 → đúng 2 org, còn lại 429; `org:create` không tính; sang ngày mới tạo được;
  cookie sai/hết hạn → 401; email đã thuộc người khác → 409, không tạo org; giới hạn `0` → `google_not_linked` và 404.
- Browser pass (Playwright, Google giả, `CAI_SIGNUP_DAILY_LIMIT=1`): `/mnt/project-files/reviews/self-serve-signup/README.md`
  (form, tạo org, màn đồng ý Google giả, Tổng quan của org mới với thẻ "Dựng tổ chức của bạn", hết suất, màn điện thoại,
  cookie hết hạn).
- Chưa chạy: Google thật trên deployment demo (một Gmail chưa liên kết tạo org, đăng xuất, đăng nhập lại).

## Kết quả review

Tự review của thread: không còn vấn đề chặn. Giới hạn đã biết (không làm, theo Ngoài phạm vi): không captcha hay giới hạn
theo IP; org tự đăng ký dùng chung khóa model của deployment; mỗi org mới kết nối Drive/Calendar tốn một suất trong trần
100 người của app Google chưa xác minh (§4).
