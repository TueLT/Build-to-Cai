# SPEC 098 — Tự yêu cầu tạo org, người vận hành nền tảng duyệt

- Trạng thái: **Draft** 20/10/2026, chờ owner duyệt. Chưa viết code.
- Issue/PR: bổ sung khi mở PR
- Owner và nhóm phối hợp: BE (đăng nhập Google, quyền, tạo org), FE (màn đăng nhập, màn yêu cầu, tab Quản trị)
- Người/ngày phê duyệt: chưa có
- Bước trong Scope: bước 4 (Template, member, assignment); nối tiếp [Spec 089](089-new-org-admin-onboarding.md) (org mới
  với Template khởi đầu và trợ lý quản trị), mở phần Spec 089 để ngoài phạm vi ("đăng ký tự phục vụ, hay quyền cấp nền
  tảng phía trên org").
- Quyết định nền: [Spec 057](057-google-sign-in-and-meetings.md) (đăng nhập Google, phiên cookie),
  [Spec 087](087-template-definitions-and-spaces.md) và [ADR 016](../decisions/016-template-definitions-and-child-orgs.md)
  (org gốc, space, `principals` theo org), [policy decisions](../decisions/policy-framework-decisions.md) (mọi quyết định
  qua `PlatformServices.authorize`, có audit).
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
- **Mọi quyền nằm trong một org** (grant sinh từ Template); chưa có quyền nào ở cấp deployment. Review PR #200 đã ghi rủi
  ro "admin nào cũng tạo được vô số org" (`docs/specs/089-new-org-admin-onboarding.md:60-62`).
- Một email Google thuộc đúng một người ở một org gốc trong cả deployment (`backend/persistence/schema.py:1371`).

## Quyết định của owner (20/10/2026)

1. Ai tạo org mới: owner chọn **tự phục vụ, có owner duyệt** ("No i want self serve with approval from me"), thay cho
   phương án chỉ người vận hành tạo.
2. Người dùng cuối không tự đăng ký; admin của org thêm họ (giữ nguyên hiện nay).
3. Duyệt ở đâu: trong cAI, tab **Tổ chức** của trang Quản trị, chỉ người vận hành thấy (trả lời "Where do i approve it").

Mặc định thread chọn (owner có thể đổi khi duyệt spec):

- Danh sách người vận hành nằm trong cấu hình deployment (`CAI_PLATFORM_OPERATORS`), không trong Template.
- cAI không gửi email: người yêu cầu biết kết quả khi đăng nhập lại; owner thấy số yêu cầu chờ trên nhãn tab.
- Org được duyệt luôn khởi đầu bằng Template khởi đầu (`templates/starter`, Spec 089).

## Cách ngành làm

Chi tiết và nguồn ở file nghiên cứu. Tóm tắt:

- **Người tạo là chủ đầu tiên.** Slack: "You can become a primary owner by creating your own workspace"
  (https://slack.com/help/articles/360038161033). Stytch: member tạo qua discovery "will automatically be granted the
  `stytch_admin` Role".
- **Chặn đăng ký tự do bằng danh sách chờ có duyệt.** Clerk Waitlist: "users can register their interest in your app by
  joining a waitlist", dành cho "apps in early development stages"
  (https://clerk.com/docs/guides/secure/restricting-access). Đây là mô hình owner chọn.
- **Xác minh email trước khi tạo org** (hướng dẫn cộng đồng Auth0). Google sign-in đã bắt buộc `email_verified`.
- **Người dùng cuối do admin mời/thêm**: "Admins explicitly invite teammates, assign roles, and control access"
  (https://workos.com/blog/b2b-saas-onboarding-organizations-users).

## Mục tiêu

1. Một người có tài khoản Google chưa thuộc org nào **gửi yêu cầu tạo org** ngay sau khi đăng nhập Google.
2. Người vận hành nền tảng **duyệt hoặc từ chối** yêu cầu trong tab Quản trị › Tổ chức.
3. Duyệt → org mới trên Template khởi đầu, người yêu cầu là admin (`org-admin`) với email Google đã liên kết; lần đăng
   nhập sau họ vào thẳng org mới (thẻ "Dựng tổ chức của bạn", Spec 089).
4. Quyền duyệt là **quyền cấp deployment**, đi qua `PlatformServices.authorize` và có audit như mọi route.
5. Người dùng cuối vẫn không tự đăng ký được.

## Ngoài phạm vi

- Gửi email (báo người yêu cầu, báo người vận hành), lời mời có hạn qua email.
- Chọn Template khác khi duyệt, xóa/tắt org, chuyển chủ org, giới hạn số org mỗi người.
- Tự động nhận người theo tên miền email, SSO doanh nghiệp, SCIM.
- Chống spam theo IP/captcha. Mỗi tài khoản Google chỉ có một yêu cầu đang chờ; người vận hành từ chối được.
- Người vận hành vào xem dữ liệu của org khác: quyền duyệt không mở gì bên trong org đã tạo (giữ tường như space, ADR 016).
- Thanh toán, gói dịch vụ.

## Thiết kế

```mermaid
sequenceDiagram
  actor R as Người yêu cầu
  participant W as Web cAI
  participant A as API cAI
  participant G as Google
  actor O as Người vận hành
  R->>W: Đăng nhập bằng Google
  W->>G: openid email profile
  G-->>A: ID token đã xác minh
  A->>A: Không khớp người nào
  A-->>W: Cookie cai_signup, chuyển tới /signup
  R->>A: Gửi yêu cầu: tên org, ghi chú
  A-->>R: Đang chờ duyệt
  O->>A: Quản trị, tab Tổ chức: Duyệt
  A->>A: authorize org_request.decide, tạo org từ starter, liên kết email
  R->>W: Đăng nhập lại bằng Google
  A-->>W: Phiên trong org mới, thẻ Dựng tổ chức
```

### 1. Người vận hành nền tảng (quyền cấp deployment)

- Biến môi trường `CAI_PLATFORM_OPERATORS`: danh sách email Google, phân tách bằng dấu phẩy, chữ thường hóa khi đọc
  (`backend/runtime_config.py`, có validation như các biến khác). Trống hoặc không đặt → tính năng tắt (§2 giữ thông báo
  `google_not_linked` như cũ, route §4 trả 403).
- Người vận hành là **người thật của một org** (ví dụ owner trong org của mình) có email Google đã liên kết nằm trong danh
  sách. Không có phiên ngoài org.
- Resource mới `ResourceType.PLATFORM = "platform"`, một resource duy nhất `platform:deployment`. Action mới:
  `org_request.read` (READ) và `org_request.decide` (EFFECT, bind digest của quyết định).
- **Rule người vận hành**, vật chất hóa như owner rule S2 (`backend/governance/auth/owner.py`): khi
  `TemplatePolicyRepository.current_policy` (`backend/template/repository.py:163`) dựng policy của một org, thêm grant
  hai action trên cho user principal của org đó có email liên kết thuộc danh sách. Khóa cache policy gồm cả danh sách và
  email liên kết. Template không khai được hai action này; validator từ chối nếu khai.
- Vì grant gắn với principal trong org của chính họ, quyết định duyệt vẫn audit dưới org đó qua đường `authorize` hiện có.

### 2. Đăng nhập: tài khoản chưa thuộc org nào

- Trong `callback` (`backend/task_services/auth.py:219-221`), khi `_match` trả `None` **vì không có email liên kết**
  (`google_account_not_linked`) và tính năng bật: đặt cookie `cai_signup` rồi chuyển tới `/signup`. Các lý do khác
  (`google_sub_mismatch`, `google_identity_changed`, `principal_disabled`) giữ `google_not_linked` như cũ.
- `cai_signup`: httpOnly, `SameSite=Lax`, `Secure` khi `CAI_ENV` khác `local`, hạn 30 phút; nội dung `{sub, email,
  name, exp}` ký HMAC bằng `CAI_SESSION_SECRET`. Không tạo phiên, không chạy bước kết nối Calendar
  (`chain_link_after_signin`) cho người chưa thuộc org.
- Hệ quả với Google: người yêu cầu chỉ cấp `openid email profile` (scope không nhạy cảm), nên **không tính vào trần 100
  người** của app Google chưa xác minh. Chỉ khi được duyệt và đăng nhập lại, bước kết nối Drive/Calendar mới tính một suất.

### 3. Màn yêu cầu (`/signup`)

- Đọc `GET /api/v1/signup` (cookie `cai_signup`). Không có cookie hợp lệ → về `/login`.
- Chưa có yêu cầu: dòng giải thích "Tài khoản Google này chưa thuộc tổ chức nào. Nếu tổ chức của bạn đã dùng cAI, nhờ
  quản trị viên thêm email của bạn." và form **Yêu cầu tạo tổ chức**: tên tổ chức (1–80 ký tự), tên của bạn (điền sẵn từ
  Google, 1–80), ghi chú cho người duyệt (tùy chọn, tối đa 500). Nút Gửi.
- Đang chờ: "Yêu cầu tạo «tên org» đang chờ duyệt", ngày gửi. Mỗi lần đăng nhập Google khi còn chờ đều về màn này.
- Bị từ chối: lý do (nếu có) và cho gửi yêu cầu mới.
- Đã duyệt: người dùng không thấy màn này nữa vì đăng nhập khớp email (§5).

### 4. Tab Quản trị › Tổ chức

- Tab mới `organizations` trong `apps/web/src/components/workspace/AdminView.tsx` (cạnh `spaces`). Hiện khi probe
  `GET /api/v1/platform/org-requests` thành công (cùng cách `accessProbes.ts`). Mục Quản trị hiện khi probe admin **hoặc**
  probe này thành công.
- Nhãn tab kèm số yêu cầu đang chờ.
- Danh sách yêu cầu (chờ trước, rồi đã xử lý gần đây): tên người, email, tên org, ghi chú, ngày gửi, trạng thái.
- **Duyệt**: hộp thoại xác nhận, sửa được tên org. **Từ chối**: hộp thoại với lý do (tùy chọn, tối đa 500).
- Bên dưới: danh sách org gốc của deployment (tên, admin, ngày tạo, Template đang chạy), chỉ đọc.

### 5. Duyệt = tạo org

- Lõi của `_create_org` (`backend/template/cli.py:156`) tách thành service dùng chung (ví dụ
  `backend/template/org_create.py`); CLI `org:create` gọi lại service đó, hành vi không đổi.
- Duyệt một yêu cầu, trong một transaction:
  - `authorize(org_request.decide, platform:deployment)` với digest `{request_id, decision, org_name}`.
  - Yêu cầu phải còn `pending` (khóa dòng); email chưa bị gán cho ai (`google_email_taken` → 409, yêu cầu giữ `pending`).
  - `org_id` = `org-` + slug của tên org (ASCII, bỏ dấu tiếng Việt), thêm `-2`, `-3`… nếu trùng. `principal_id` của
    admin = `user-` + slug + `-admin` theo cùng quy tắc.
  - Seed Template khởi đầu cho org mới, admin giữ `org-admin`, liên kết email **và `sub`** Google của người yêu cầu.
  - Ghi `status=approved`, `org_id`, người duyệt, thời điểm. Audit `org_request.approved`.
- Từ chối: `authorize(org_request.decide, …)`, ghi `status=declined`, lý do, người duyệt. Audit `org_request.declined`.

### 6. Dữ liệu

Migration `0075_org_requests`, bảng `org_requests`:

| Cột | Ghi chú |
| --- | --- |
| `request_id` | UUID, khóa chính |
| `google_sub`, `email` | email chữ thường; partial unique index `(google_sub) WHERE status = 'pending'` |
| `display_name`, `org_name`, `note` | độ dài như §3 |
| `status` | `pending`, `approved`, `declined` |
| `org_id`, `admin_principal_id` | có khi `approved` |
| `decided_by`, `decided_at`, `decline_reason` | có khi đã xử lý |
| `created_at`, `updated_at`, `version` | như các bảng khác |

## Phạm vi file/module

- BE: `backend/runtime_config.py`, `backend/governance/auth/actions.py`, `backend/governance/auth/operators.py` (mới),
  `backend/template/repository.py`, `backend/template/validate.py`, `backend/template/cli.py`,
  `backend/template/org_create.py` (mới), `backend/task_services/auth.py`, `backend/task_services/org_requests.py` (mới),
  `backend/api/auth.py`, `backend/api/platform.py` (mới), `backend/api/main.py`, `backend/persistence/schema.py`,
  `backend/persistence/org_requests.py` (mới), `backend/migrations/versions/0075_org_requests.py` (mới).
- FE: `apps/web/src/components/auth/LoginView.tsx`, `apps/web/src/components/auth/SignupView.tsx` (mới),
  `apps/web/src/components/workspace/AdminView.tsx`, `apps/web/src/components/workspace/OrganizationsTab.tsx` (mới),
  `apps/web/src/components/workspace/accessProbes.ts`, `apps/web/src/App.tsx`, `apps/web/src/api/*`, `apps/web/src/i18n/locales/{vi,en}.ts`.
- Test: `backend/tests/route_authorization.py`, unit/integration mới cho §1, §2, §5; test FE cho màn `/signup` và tab.
- Tài liệu: `.env.example`, `docs/development.md`, `docs/decisions/policy-framework-decisions.md` (thêm rule người vận hành),
  `contracts/openapi.json` (sinh lại).

## Dependency và contract

| Method, path | Xác thực | Kết quả |
| --- | --- | --- |
| `GET /api/v1/signup` | cookie `cai_signup` | `{email, display_name, request: null \| {status, org_name, created_at, decided_at, decline_reason}}`; 401 khi thiếu/hết hạn |
| `POST /api/v1/signup/org-requests` | cookie `cai_signup`, `Idempotency-Key` | 201 `{request_id, status}`; 409 `request_pending`, 409 `google_email_taken`; 404 khi tính năng tắt |
| `GET /api/v1/platform/org-requests` | phiên, `org_request.read` | danh sách, phân trang 50/100; `pending_count` |
| `POST /api/v1/platform/org-requests/{id}/approve` | phiên, `org_request.decide`, `Idempotency-Key` | `{request_id, status, org_id}`; 409 `request_not_pending`, 409 `google_email_taken` |
| `POST /api/v1/platform/org-requests/{id}/decline` | phiên, `org_request.decide`, `Idempotency-Key` | `{request_id, status}`; 409 `request_not_pending` |
| `GET /api/v1/platform/orgs` | phiên, `org_request.read` | org gốc: `org_id`, tên, admin, ngày tạo, Template |

- Hai route `/signup` vào `PUBLIC_ROUTES` của `backend/tests/route_authorization.py` với lý do: danh tính là cookie ký từ ID
  token Google đã xác minh, không có phiên hay dữ liệu org; ghi audit dưới `UNKNOWN_ORG_ID` như `auth.signin_denied`.
  Bốn route `/platform` vào `ROUTES` với 403 cho member không role.
- Không đổi contract route hiện có. `google_not_linked` vẫn dùng khi tính năng tắt hoặc vì lý do khác §2.

## Acceptance criteria

1. `CAI_PLATFORM_OPERATORS` trống: tài khoản Google lạ vẫn thấy `google_not_linked`; route `/signup` trả 404, route
   `/platform` trả 403.
2. Bật: tài khoản Google lạ đăng nhập → `/signup`; không có phiên `cai_session`, không chuyển tới màn đồng ý
   Drive/Calendar.
3. Gửi yêu cầu hợp lệ → `pending`; gửi lần hai khi còn chờ → 409 `request_pending`; email đã liên kết → 409.
4. Cookie `cai_signup` sửa tay, hết hạn hoặc ký bằng secret khác → 401.
5. Member không role, kể cả admin của một org mà email không thuộc danh sách, gọi route `/platform` → 403 và có audit deny.
6. Người vận hành duyệt → org mới có Template khởi đầu v1, người yêu cầu giữ `org-admin`, email và `sub` đã liên kết,
   audit `org_request.approved`; người yêu cầu đăng nhập lại vào thẳng org mới và thấy thẻ "Dựng tổ chức của bạn".
7. Duyệt hai lần (hoặc hai người vận hành cùng lúc) → đúng một org được tạo, lần sau 409 `request_not_pending`.
8. Từ chối → người yêu cầu thấy lý do ở `/signup` và gửi được yêu cầu mới.
9. Người vận hành không có quyền gì trong org vừa duyệt (gọi route của org đó → 403/không có phiên ở đó).
10. `npm run org:create` chạy như trước (test hiện có vẫn qua).

## Verification

Dự kiến, chưa chạy:

- `npm run test:api` (unit: rule người vận hành, cookie ký, slug, route table), `npm run test:db` (integration: luồng §2–§5, tranh chấp
  duyệt, audit), `npm test` (FE: màn `/signup` ba trạng thái, tab Tổ chức), `npm run build`.
- Browser pass (rule của owner): trên máy owner hoặc Playwright trong cloud với Google giả lập ở test; chụp màn `/signup`
  (trống, chờ, từ chối), tab Tổ chức (có yêu cầu, sau duyệt), lần đăng nhập đầu của admin mới.
- Thử với Google thật trên deployment demo: một Gmail chưa liên kết gửi yêu cầu, owner duyệt, Gmail đó đăng nhập lại.

## Kết quả review

Chưa có.
