# SPEC 008 — Màn đăng nhập demo (UI-only)

- Trạng thái: Draft
- Issue/PR: bổ sung liên kết khi mở PR
- Owner và nhóm phối hợp: FE; cần Project Lead xác nhận phạm vi
- Người/ngày phê duyệt: chưa có

## Bối cảnh và giới hạn approval

Yêu cầu đến từ trao đổi nhóm ngày 21/09/2026: dựng màn đăng nhập cơ bản gồm tên đăng nhập,
mật khẩu và nút đăng nhập với Google.

Màn đăng nhập thuộc **F24 — SSO và Settings/Access** ([scope](../scope.md), [roadmap](../../roadmap.md))
và phụ thuộc **T05 — SSO setup**. Cả F24 và T05 **chưa được duyệt**; [todo](../../todo.md) ghi rõ
"T05 và T01/T02: vẫn pending, không áp dụng số liệu hay lựa chọn tenant/site/SSO từ proposal".

Spec này vì vậy **không triển khai F24**. Nó chỉ dựng giao diện đăng nhập chạy hoàn toàn ở client,
dùng bộ danh tính demo sẵn có, và phải được thay thế khi T05 có kết quả. Trước khi merge cần
Project Lead xác nhận rằng một màn đăng nhập mô phỏng được phép tồn tại trong repo ở giai đoạn này.

## Mục tiêu

Người dùng mở ứng dụng thấy màn đăng nhập trước workspace, chọn được danh tính demo để vào làm
việc, và đăng xuất được để quay lại màn đăng nhập.

1. Màn đăng nhập có form tên đăng nhập + mật khẩu và nút "Đăng nhập với Google".
2. Đăng nhập thành công đặt danh tính hiện hành (`devUser`) cho toàn bộ workspace, thay cho việc
   ứng dụng tự khởi động bằng `DEFAULT_DEV_USER`.
3. Phiên được giữ qua reload trang; có đường đăng xuất rõ ràng.
4. Giao diện chạy đúng ở cả theme sáng và tối, song ngữ vi/en, và ghi nhãn rõ đây là đăng nhập
   mô phỏng.

## Ngoài phạm vi

- SSO doanh nghiệp, OAuth Google thật, Google Identity Services, client ID/secret.
- Endpoint xác thực ở backend, token, refresh, session server-side, cookie.
- Thay đổi cơ chế nhận diện `X-Dev-User` hiện hành hoặc `CAI_DEV_IDENTITY`.
- Đăng ký tài khoản, quên mật khẩu, đổi mật khẩu, xác thực hai yếu tố.
- Role matrix, màn Settings/Access của F24.
- Thêm router (`react-router` hoặc tương đương). [ADR 006](../decisions/006-frontend-ui-stack.md)
  ghi router **vẫn chưa chọn**; thêm router là quyết định riêng cần ADR, không nằm trong task này.
- Thêm bất kỳ dependency mới nào vào `apps/web/package.json`.
- Tài khoản `user-khong-quyen` trong [configs/demo-users.json](../../configs/demo-users.json): xem
  mục "Giới hạn đã biết".

## Phạm vi file/module

Allowed paths:

| Đường dẫn | Loại | Nội dung |
| --- | --- | --- |
| `apps/web/src/auth/session.ts` | mới | Đọc/ghi/xóa phiên trong `localStorage` |
| `apps/web/src/auth/session.test.ts` | mới | Unit test cho session |
| `apps/web/src/components/auth/LoginView.tsx` | mới | Component màn đăng nhập |
| `apps/web/src/components/auth/LoginView.test.tsx` | mới | Unit test cho LoginView |
| `apps/web/src/App.tsx` | sửa | Chọn nhánh render login/workspace, truyền `onLogout` |
| `apps/web/src/App.test.tsx` | sửa | Seed phiên để các test hiện có vẫn vào thẳng workspace |
| `apps/web/src/components/workspace/Sidebar.tsx` | sửa | Thêm nút Đăng xuất |
| `apps/web/src/i18n/locales/vi.ts` | sửa | Thêm namespace `auth.*` |
| `apps/web/src/i18n/locales/en.ts` | sửa | Thêm namespace `auth.*` |
| `apps/web/src/styles.css` | sửa | Class layout cho màn đăng nhập nếu cần, dùng token sẵn có |

Không sửa file nào ngoài bảng trên. `apps/web/src/api/**`, `backend/**`, `contracts/**` và
`configs/**` giữ nguyên.

## Thiết kế

### Luồng gate

`App()` tại [apps/web/src/App.tsx](../../apps/web/src/App.tsx) hiện giữ state `devUser` và render
thẳng `WorkspaceApp`. Thay bằng:

```
App()
  session: PersonaId | null = loadSession()     // khởi tạo lazy từ localStorage
  session == null → <LoginView onSuccess={id => { saveSession(id); setSession(id); }} />
  session != null → <WorkspaceApp key={session} devUser={session} setDevUser={...} onLogout={...} />
```

`setDevUser` (bộ chuyển persona trong Sidebar) ghi kèm `saveSession` để phiên và danh tính hiện
hành không lệch nhau. Prop `key={session}` giữ nguyên hành vi reset state khi đổi danh tính.

Điều hướng vẫn bằng React state, không thêm router.

### Module `auth/session.ts`

Một module nhỏ, không phụ thuộc React, để component và test dùng chung.

- Khóa lưu: `cai-session-user` (cùng kiểu với `cai-language` đã dùng trong
  [i18n/index.ts](../../apps/web/src/i18n/index.ts)).
- `loadSession(): PersonaId | null` — trả `null` khi không có giá trị, khi giá trị không thuộc
  `DEV_PERSONAS`, hoặc khi truy cập `localStorage` ném lỗi.
- `saveSession(id: PersonaId): void` — bỏ qua lỗi ghi, không làm vỡ ứng dụng.
- `clearSession(): void`.
- Không lưu mật khẩu và không lưu bất kỳ dữ liệu nào ngoài `principal_id`.

### Component `LoginView`

Card canh giữa màn hình, rộng tối đa 380px. Màu sắc lấy từ token đã có trong
[styles.css](../../apps/web/src/styles.css): `--card`, `--border`, `--radius-lg`, `--shadow`,
`--muted-foreground`, `--red`; nút dùng class `.btn` và `.btn.primary` sẵn có. Không hardcode mã
màu, nhờ đó theme tối qua `[data-theme="dark"]` chạy sẵn.

Thành phần:

1. Logo: `public/logo-light.svg` / `logo-dark.svg` đã có trong repo.
2. Trường **Tên đăng nhập**: `input type="text"`, `autoComplete="username"`.
3. Trường **Mật khẩu**: `input type="password"`, `autoComplete="current-password"`, kèm nút
   hiện/ẩn dùng icon `Eye`/`EyeOff` của `lucide-react` (đã có trong dependency).
4. Nút **Đăng nhập** (`.btn.primary`, `type="submit"`).
5. Dải phân cách "hoặc".
6. Nút **Đăng nhập với Google** (`.btn`, `type="button"`), logo Google bằng inline SVG — không
   thêm dependency, không tải tài nguyên ngoài.
7. Nhãn mô phỏng: tái dùng
   [MockDataBadge](../../apps/web/src/components/common/MockDataBadge.tsx) kèm một dòng ghi rõ
   đây là đăng nhập mô phỏng cho demo và SSO thật thuộc T05 chưa triển khai.

Accessibility: bọc trong `<form onSubmit>`; mỗi input có `<label htmlFor>`; input sai đặt
`aria-invalid="true"`; thông báo lỗi đặt trong phần tử `role="alert"`; sau khi submit lỗi, focus
chuyển về trường lỗi đầu tiên.

### Quy tắc xác thực phía client

Kiểm theo thứ tự, dừng ở lỗi đầu tiên:

| Điều kiện | Thông báo |
| --- | --- |
| Tên đăng nhập rỗng sau khi trim | "Vui lòng nhập tên đăng nhập" |
| Mật khẩu ngắn hơn 6 ký tự | "Mật khẩu tối thiểu 6 ký tự" |
| Tên đăng nhập không thuộc `DEV_PERSONAS` | "Tên đăng nhập hoặc mật khẩu không đúng" |
| Còn lại | Thành công, gọi `onSuccess(principalId)` |

Mật khẩu **chỉ** được kiểm độ dài. Repo cấm commit credential
([CONTRIBUTING](../../CONTRIBUTING.md), [AGENTS](../../AGENTS.md)) nên không đặt cặp
tên đăng nhập/mật khẩu cố định nào trong mã nguồn, tài liệu hay test.

Thông báo cho tài khoản không tồn tại và cho mật khẩu sai là **một chuỗi duy nhất**, không phân
biệt, để giao diện không tiết lộ tài khoản nào có tồn tại. Đây là hành vi UI; nó không thay thế
kiểm soát ở backend.

Nút "Đăng nhập với Google" gọi thẳng `onSuccess(DEFAULT_DEV_USER)`, không mở popup, không gọi
mạng, không đọc biến môi trường.

`LoginView` **không gọi `fetch`** và không tham chiếu tới bất kỳ đường dẫn API nào.

### Đăng xuất

Nút Đăng xuất (icon `LogOut` của `lucide-react`) đặt ngay dưới khối danh tính trong
[Sidebar.tsx](../../apps/web/src/components/workspace/Sidebar.tsx). Bấm nút gọi `clearSession()` và
đưa ứng dụng về màn đăng nhập. Dropdown chuyển persona hiện có **giữ nguyên**, không thay thế.

### i18n

Thêm namespace `auth.*` vào **cả hai** file [vi.ts](../../apps/web/src/i18n/locales/vi.ts) và
[en.ts](../../apps/web/src/i18n/locales/en.ts), tiếng Việt là mặc định. Không để chuỗi cứng tiếng
Việt trong JSX ngoài giá trị fallback của `t()`, đúng kiểu đang dùng trong `App.tsx` và `Sidebar.tsx`.

## Dependency và contract

- **Không thay đổi contract.** Không thêm/sửa endpoint, schema, event hay header. `contracts/openapi.json`
  và `apps/web/src/api/schema.d.ts` giữ nguyên.
- Không thêm dependency; `apps/web/package.json` và lockfile giữ nguyên.
- Phụ thuộc mã nguồn hiện có: `DEV_PERSONAS`, `DEFAULT_DEV_USER`
  ([api/identities.ts](../../apps/web/src/api/identities.ts)), `PersonaId`
  ([types/cai-workspace.ts](../../apps/web/src/types/cai-workspace.ts)), `MockDataBadge`, token CSS
  trong `styles.css`, `lucide-react`, `react-i18next`.
- Backend không bị ảnh hưởng: sau khi đăng nhập, mọi lời gọi vẫn gửi `X-Dev-User` như trước.
- Tương thích ngược: người đang dùng app sẽ thấy màn đăng nhập ở lần mở tiếp theo. Không có dữ liệu
  nào cần migrate.
- Khi T05 hoàn thành, `auth/session.ts` và phần xác thực trong `LoginView` bị thay thế; phần trình
  bày của `LoginView` có thể giữ lại.

## Acceptance criteria

1. Mở ứng dụng khi `localStorage` chưa có `cai-session-user`: hiển thị màn đăng nhập, **không**
   hiển thị Sidebar/Topbar/workspace.
2. Màn đăng nhập hiển thị đủ: trường tên đăng nhập, trường mật khẩu, nút hiện/ẩn mật khẩu, nút
   "Đăng nhập", nút "Đăng nhập với Google", và nhãn cho biết đây là đăng nhập mô phỏng.
3. Submit với tên đăng nhập rỗng: hiển thị "Vui lòng nhập tên đăng nhập" trong phần tử `role="alert"`;
   không vào workspace.
4. Submit với mật khẩu dưới 6 ký tự: hiển thị "Mật khẩu tối thiểu 6 ký tự"; không vào workspace.
5. Submit với tên đăng nhập không thuộc `DEV_PERSONAS` và mật khẩu đủ dài: hiển thị "Tên đăng nhập
   hoặc mật khẩu không đúng"; không vào workspace; thông báo **không** cho biết tài khoản có tồn tại
   hay không.
6. Submit với `user-van-hanh` và mật khẩu đủ dài: vào workspace; `localStorage.cai-session-user`
   bằng `user-van-hanh`.
7. Submit với `user-nhan-luc` và mật khẩu đủ dài: vào workspace với danh tính đó; dữ liệu trong
   workspace hiển thị theo quyền của danh tính này.
8. Bấm "Đăng nhập với Google": vào workspace với `DEFAULT_DEV_USER`; không phát sinh request mạng
   nào từ hành động này.
9. Bấm nút hiện mật khẩu: `type` của input đổi giữa `password` và `text`.
10. Reload trang sau khi đăng nhập: vào thẳng workspace, không hỏi lại.
11. Bấm Đăng xuất trong Sidebar: về màn đăng nhập; `cai-session-user` bị xóa khỏi `localStorage`.
12. `localStorage.cai-session-user` chứa giá trị rác (ví dụ `"khong-ton-tai"`): ứng dụng hiển thị
    màn đăng nhập thay vì lỗi runtime.
13. Đổi persona bằng dropdown trong Sidebar: `cai-session-user` cập nhật theo, reload giữ đúng
    persona vừa chọn.
14. Mọi chuỗi hiển thị trên màn đăng nhập đều có khóa trong cả `vi.ts` và `en.ts`.
15. Chuyển theme tối: màn đăng nhập đọc được, không có vùng chữ trùng màu nền; không có mã màu
    cứng trong `LoginView.tsx`.
16. `LoginView.tsx` không chứa lời gọi `fetch` và không chứa cặp tên đăng nhập/mật khẩu cố định nào.

## Verification

Chạy từ root repo:

| Lệnh | Mục đích |
| --- | --- |
| `npm test` | Vitest: `LoginView.test.tsx`, `session.test.ts` và toàn bộ test hiện có |
| `npm run build` | `tsc --noEmit` rồi `vite build` |

Test dự kiến viết:

- `apps/web/src/auth/session.test.ts`: `loadSession` trả `null` khi trống; trả đúng giá trị sau
  `saveSession`; trả `null` với giá trị không thuộc `DEV_PERSONAS`; `clearSession` xóa khóa;
  không ném lỗi khi `localStorage` không truy cập được.
- `apps/web/src/components/auth/LoginView.test.tsx` (Vitest + React Testing Library, đặt cạnh
  component theo lệ hiện có trong repo): phủ acceptance 2, 3, 4, 5, 6, 8, 9.
- `apps/web/src/App.test.tsx`: bổ sung `beforeEach` seed `cai-session-user` để các test hiện có
  tiếp tục kiểm workspace; thêm một test cho acceptance 1 và một test cho acceptance 12.

Acceptance 7, 10, 11, 13, 15 kiểm bằng tay trên `npm run dev` (cần backend ở cổng 8000 cho phần
dữ liệu workspace); ghi evidence bằng ảnh chụp màn hình trong PR.

Chưa lên kế hoạch bổ sung Playwright spec trong task này. Nếu không chạy `npm run test:e2e`, PR
phải ghi vào mục "Phần chưa kiểm chứng" thay vì khẳng định đã chạy.

## Giới hạn đã biết

- **Đây không phải xác thực.** Toàn bộ kiểm tra nằm ở client và người dùng có thể bỏ qua bằng cách
  ghi thẳng vào `localStorage`. Không được trình bày task này như F24 đã hoàn thành, và không được
  dùng nó làm bằng chứng rằng SSO, RBAC hay identity mapping đã xong.
- **Chỉ nhận hai tài khoản.** `PersonaId` hiện chỉ có `user-van-hanh` và `user-nhan-luc`, trong khi
  `configs/demo-users.json` có thêm `user-khong-quyen`. Mở rộng type sẽ kéo theo `DEV_PERSONAS`,
  Sidebar và phần kiểm quyền, nên để ngoài phạm vi; `user-khong-quyen` không đăng nhập được qua
  màn này.
- **Chạm file dùng chung.** `App.tsx`, `App.test.tsx` và `Sidebar.tsx` là file nhiều người sửa.
  Diff giữ ở mức tối thiểu và phải nêu rõ trong PR.
- Nút "Đăng nhập với Google" không thực hiện OAuth. Phải giữ nhãn mô phỏng cho đến khi có T05.

## Kết quả review

Chưa có. Cần:

- Project Lead xác nhận màn đăng nhập mô phỏng được phép làm khi F24/T05 còn pending, và duyệt spec này.
- Team lead FE review.
- Kết quả `npm test` và `npm run build` kèm trong PR; phần kiểm bằng tay kèm evidence; phần chưa
  kiểm chứng ghi rõ.
