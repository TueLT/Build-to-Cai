# SPEC 174 — Đăng nhập bằng Google chỉ để đăng nhập, kết nối Google làm riêng

- Trạng thái: **Draft, đã cài trên nhánh của PR** — owner (Project Lead) đã chốt hướng trong thread "Grill me to spec
  changes" và bảo bắt đầu cài; chờ owner review PR và full suite trên laptop.
- Issue/PR: PR spec của thread "Grill me to spec changes" (cùng Spec 175–178).
- Owner và nhóm phối hợp: BE (đăng nhập, tự đăng ký) + FE (thông báo sau đăng nhập).
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead — duyệt hướng trong thread; văn bản chờ review PR.
- Nền: [Spec 057](057-google-sign-in-and-meetings.md) §1 và bản sửa "kết nối Calendar ngay khi đăng nhập" (Q4),
  [Spec 098](098-self-serve-org-signup.md) (tự đăng ký tổ chức), [Spec 114](114-org-invites.md) (lời mời),
  [Spec 130](130-connector-standard.md) (Cài đặt › Kết nối, `/connectors/my`), [Spec 137](137-connect-card-in-conversation.md)
  (thẻ Kết nối trong hội thoại), [Spec 175](175-personal-or-shared-connectors.md) (chế độ Cá nhân / Dùng chung).

Đường dẫn code tính từ gốc repo, đối chiếu trên `main` tại `e8ee634`.

## Hiện trạng (trước spec này)

- Đăng nhập Google chỉ xin `openid email profile` (`backend/integrations/google_signin.py`, `SCOPES`); token Google đổi
  được ở callback chỉ dùng để đọc ID token rồi bỏ. Phần này đúng và giữ nguyên.
- Nhưng ngay sau khi đăng nhập thành công, `AuthServices.callback` (`backend/task_services/auth.py`) gọi
  `ConnectorServices.chain_link_after_signin` (`backend/task_services/connectors.py`): org đã bật một mục `user_oauth` và
  người này chưa kết nối (hoặc cần kết nối lại) thì trình duyệt **không** về `next` mà bị đưa thẳng sang màn đồng ý của
  Google (Drive/Calendar cá nhân) với cùng email, rồi quay về qua `GET /api/v1/auth/google/calendar-return`.
- Tự đăng ký tổ chức làm y hệt sau khi tạo org (`backend/task_services/signup.py`, `create_org`).
- Web đọc `?calendar=connected|skipped|error` một lần để hiện thông báo (`apps/web/src/components/auth/CalendarChainNotice.tsx`,
  gắn ở `App.tsx`).

Owner: người dùng đăng nhập bằng Google thì nền tảng tự dựng kết nối Google Workspace/Calendar; owner muốn người dùng tự
làm việc đó, riêng, ở màn Kết nối.

## Cách ngành làm

| Nguồn | Điểm chính | Hệ quả cho cAI |
|---|---|---|
| [Google, incremental authorization](https://developers.google.com/identity/sign-in/web/incremental-auth) | Lúc đăng nhập chỉ xin scope cơ bản (`profile`); xin thêm scope "khi người dùng muốn làm một việc cần scope đó"; dùng khi màn đồng ý quá nặng làm người dùng bỏ đăng nhập | Đăng nhập chỉ đăng nhập; quyền Drive/Calendar xin khi cần |
| [Claude, Google Workspace connectors](https://support.claude.com/en/articles/10166901) | Mỗi người tự xác thực connector Google trước khi dùng, tách khỏi đăng nhập Claude | Kết nối là một bước riêng của người dùng |
| Grok Bot Team Bots (`/mnt/project-files/research/north-star/grok-bot-docs.md`) | Plugin OAuth: mỗi người kết nối "on first need" | Thẻ Kết nối trong hội thoại khi agent cần (đã có, Spec 137) |

## Mục tiêu

1. Đăng nhập và tự đăng ký bằng Google chỉ tạo phiên cAI rồi về `next`; không bao giờ chuyển sang màn đồng ý của connector.
2. Người dùng kết nối Google ở Cài đặt › Kết nối, hoặc qua thẻ Kết nối trong hội thoại khi agent cần (giữ nguyên Spec 137).

## Ngoài phạm vi

- Đổi scope đăng nhập (vẫn `openid email profile`).
- Luật "tài khoản kết nối phải trùng tài khoản đăng nhập" (`expected_email`, gửi khi người dùng tự bấm Kết nối): giữ nguyên.
- Chế độ Cá nhân / Dùng chung của connector: [Spec 175](175-personal-or-shared-connectors.md).

## Thiết kế

```mermaid
flowchart LR
  login["Đăng nhập / tự đăng ký bằng Google"] --> session["Phiên cai_session"]
  session --> next["Về next (trang đích)"]
  settings["Cài đặt › Kết nối: Kết nối"] --> consent["Màn đồng ý của Google, cùng email"]
  card["Thẻ Kết nối trong hội thoại"] --> consent
  consent --> back["Về trang Kết nối hoặc hội thoại"]
```

### §1 Backend

- Bỏ `ConnectorServices.chain_link_after_signin` và hai chỗ gọi (`AuthServices.callback`, `SignupServices.create_org`):
  callback thành công trả `redirect = next_path`; tạo org trả `next = NEXT_PATH`.
- Gỡ route công khai `GET /api/v1/auth/google/calendar-return`, hàm `calendar_return`, hằng `CALENDAR_RETURN_PATH` và
  `CALENDAR_PARAM` (`backend/api/auth.py`, `backend/task_services/auth.py`). Gỡ dòng của route khỏi
  `backend/tests/unit/test_api_v1_routes.py` và `backend/tests/route_authorization.py`.
- Docstring đầu `backend/task_services/auth.py`, `backend/api/auth.py` và `backend/task_services/connectors.py` bỏ đoạn
  "Kết nối Calendar ngay sau đăng nhập".
- Không đổi luồng Kết nối tự phục vụ (`link_my_account`, `expected_email`), audit `auth.signed_in`, lời mời (Spec 114).

### §2 Web

- Xóa `CalendarChainNotice` (và test) cùng chỗ gắn ở `App.tsx` và chuỗi `auth.calendar.*` của nó; sinh lại
  `contracts/openapi.json` và `apps/web/src/api/schema.d.ts`.
- Trang Kết nối, phần "Tài khoản Google của bạn" và thẻ Kết nối trong hội thoại không đổi.

### §3 Tài liệu

- Spec 057: thêm ghi chú ở đầu mục bản sửa "kết nối Calendar ngay khi đăng nhập": bị thay bởi Spec 174.
- `docs/guides/google-workspace-setup.md` và hướng dẫn người dùng (nếu nhắc tới bước đồng ý ngay sau đăng nhập): sửa thành
  "kết nối ở Cài đặt › Kết nối hoặc khi agent hỏi".

## Quyết định

1. **Đăng nhập không còn nối sang kết nối connector**, cả đăng nhập thường lẫn tự đăng ký (owner).
2. **Chỗ kết nối:** Cài đặt › Kết nối, và thẻ Kết nối trong hội thoại khi agent cần (giữ Spec 137, cùng một luồng đồng ý).
3. **Giữ luật cùng tài khoản:** kết nối Google tự phục vụ vẫn chỉ nhận đúng email Google đã liên kết với người đó.
4. **Gỡ hẳn route `calendar-return`** thay vì giữ chuyển hướng tương thích: chỉ trình duyệt đang ở màn đồng ý đúng lúc cập
   nhật bị ảnh hưởng (về 404, đăng nhập lại là xong).

## Tiêu chí chấp nhận

1. Người đã liên kết email Google, org đã bật connector Google cá nhân, chưa kết nối: đăng nhập → về đúng `next`, không qua
   màn đồng ý; Cài đặt › Kết nối vẫn hiện "Chưa kết nối" và nút Kết nối chạy như trước.
2. Tự đăng ký tổ chức: tạo xong → `next` là trang của org mới, không chứa URL đồng ý.
3. Agent gọi tool Google khi người hỏi chưa kết nối → thẻ Kết nối trong hội thoại như Spec 137.
4. `GET /api/v1/auth/google/calendar-return` → 404; web không còn đọc tham số `calendar`.

## Test

- Unit: `backend/tests/unit/test_google_signin.py` bỏ phần `calendar_return`; `test_api_v1_routes.py` và
  `route_authorization.py` không còn route.
- DB: `backend/tests/integration/test_google_signin_calendar_chain.py` đổi thành `test_google_signin_personal_connect.py`
  (giữ fixture org có mục cá nhân và MCP server Google giả): bỏ các ca chuỗi Calendar; thêm ca "người chưa kết nối đăng
  nhập → về đúng `next`, không audit bắt đầu kết nối, `/connectors/my` vẫn `not_connected`" và ca `calendar-return` → 404;
  giữ ca nút Kết nối gửi `expected_email` (luật cùng tài khoản, Quyết định 3).
  `backend/tests/integration/test_self_signup.py`: `next` không chứa `/oauth/fake-consent`.
- Web: xóa `CalendarChainNotice.test.tsx`; `LoginView.test.tsx` không đổi.
- E2E: các spec tự đăng ký còn chờ màn đồng ý Calendar sau khi tạo tổ chức (`signup-journey.spec.ts` J1,
  `org-deletion.spec.ts` J6, `admin-drive.spec.ts`) vào thẳng `/overview`; J1 kiểm không có màn đồng ý. Spec kết nối Google
  bằng nút Kết nối (`connections-picker.spec.ts`, `default-scopes.spec.ts`, thẻ Kết nối) không đổi.

## Việc của owner

Không có.

## Hạn chế

- Người mới đăng nhập không được nhắc kết nối Google cho tới khi tự vào Cài đặt › Kết nối hoặc agent cần; đó là chủ đích.
