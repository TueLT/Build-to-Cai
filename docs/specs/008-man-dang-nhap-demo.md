# SPEC 008 — Màn đăng nhập demo (UI-only)

- Trạng thái: Draft
- Issue/PR: [PR #22 → dev_fe](https://github.com/HoangPhong210703/vsf-cAI-prj/pull/22)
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

### Bổ sung theo yêu cầu người dùng — 21/09/2026

Giữ nguyên form tên đăng nhập/mật khẩu và nút Google mô phỏng. Thêm mục riêng bên dưới Google:
**Chọn tài khoản demo để test**, gồm dropdown hai tài khoản từ `DEV_PERSONAS` và nút
**Vào bằng tài khoản demo**. Ban đầu chưa chọn tài khoản, nút bị disabled; chọn Vận hành hoặc
Nhân lực rồi bấm nút sẽ gọi `onSuccess` với đúng principal, không cần điền form/mật khẩu.
Lưu phiên, đăng xuất, chuyển persona và workspace dùng lại luồng hiện có; không đổi quyền,
trang mở đầu hoặc cách xử lý lỗi 403. Backend vẫn kiểm quyền bằng contract hiện hành.

Phạm vi bổ sung: `LoginView.tsx`, hai locale/type `auth`, test liên quan và spec này (các path
đã liệt kê bên dưới). Dependency: `DEV_PERSONAS`, `PersonaId`, `onSuccess` và session hiện có.
Acceptance bổ sung: chọn được đúng hai tài khoản; chưa chọn thì không vào được; mỗi lựa chọn
vào bằng đúng danh tính và giữ phiên; form cũ/Google hoạt động như trước; đủ chuỗi vi/en.
Đây là điều chỉnh UI được yêu cầu trong hội thoại, không xác nhận F24/T05 hay thay human review PR.

### Mục tiêu ban đầu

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
- I18n-hóa `MockDataBadge` / `MockDataNotice` (component hiện hardcode tiếng Việt) — tách task riêng.
- Lưu theme vào `localStorage`; task này chỉ sửa phần lệch state/DOM do remount gây ra.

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
| `tests/e2e/scaffold.spec.ts` | sửa | Seed phiên trước khi `goto('/')` (bắt buộc, xem "Ảnh hưởng tới E2E") |
| `tests/e2e/login.spec.ts` | mới | E2E cho màn đăng nhập và đăng xuất |

Tài liệu của chính task này, cũng được phép sửa:

| Đường dẫn | Loại | Nội dung |
| --- | --- | --- |
| `docs/specs/008-man-dang-nhap-demo.md` | mới | Spec này |
| `docs/specs/README.md` | sửa | Thêm mục "Spec UI demo" để tìm được spec này |
| `docs/superpowers/plans/2026-09-21-man-dang-nhap-demo.md` | mới | Implementation plan |

Không sửa file nào ngoài hai bảng trên. `apps/web/src/api/**`, `backend/**`, `contracts/**` và
`configs/**` giữ nguyên.

### Ảnh hưởng tới E2E hiện có — blocking

[tests/e2e/scaffold.spec.ts](../../tests/e2e/scaffold.spec.ts) mở `/` rồi chờ response
`/api/health` và kiểm `getByRole('status')` chứa "API sẵn sàng". Cả lời gọi `/api/health` lẫn phần
tử `role="status"` đều nằm trong `WorkspaceApp`. Với gate đăng nhập, Playwright chạy trên browser
context sạch nên `localStorage` trống, ứng dụng dừng ở màn đăng nhập và **cả hai assertion đều hỏng**,
không chỉ assertion cuối.

[.github/workflows/ci.yml](../../.github/workflows/ci.yml) chạy `npm run test:e2e` ở mọi
`pull_request`, nên đây là lỗi CI chặn merge, không phải phần "chưa kiểm chứng".

Cách xử lý: trong `scaffold.spec.ts` thêm `page.addInitScript` đặt sẵn `cai-session-user` trước
`page.goto('/')`, để test giữ nguyên mục đích ban đầu là kiểm FE nối BE thật. Không đổi assertion,
không đổi ý nghĩa test. Luồng đăng nhập được kiểm riêng trong `tests/e2e/login.spec.ts`.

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

### Vòng đời theme

State `theme` nằm trong `WorkspaceApp` và khởi tạo cứng bằng `'light'`, trong khi `toggleTheme` ghi
trực tiếp vào `document.documentElement` (`data-theme` + class `dark`). Vì `WorkspaceApp` được
remount theo `key`, state `theme` đã sẵn lệch khỏi DOM mỗi lần đổi persona; gate đăng nhập làm lỗi
này xuất hiện thêm ở luồng đăng xuất rồi đăng nhập lại, với triệu chứng rõ hơn: giao diện vẫn tối
nhưng nút toggle tưởng đang ở chế độ sáng, bấm một lần không có tác dụng.

Xử lý, giữ ở mức tối thiểu và chỉ vì thay đổi này làm lộ lỗi:

- Khởi tạo `theme` từ DOM thay vì hằng số: đọc `document.documentElement.dataset.theme` khi mount.
- Đăng xuất **không** đụng tới `data-theme`: màn đăng nhập kế thừa theme đang dùng, không nhấp nháy
  từ tối sang sáng.
- `LoginView` không có nút đổi theme. Màn đăng nhập chỉ cần hiển thị đúng ở cả hai theme.

Không đưa theme vào `localStorage` trong task này; đó là thay đổi hành vi riêng, ngoài phạm vi.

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

#### Ngoại lệ về màu

Quy tắc "không hardcode mã màu" có đúng **hai** ngoại lệ, cả hai đều được đăng ký ở đây để người
thực thi không phải tự quyết tài liệu nào có hiệu lực:

1. **Logo Google.** Bốn mã hex thương hiệu nằm trong SVG logo. Màu thương hiệu không được đổi theo
   theme, nên chúng không thể là token. Phạm vi ngoại lệ giới hạn trong các thuộc tính `fill` của
   SVG đó; mọi chỗ khác trong `LoginView.tsx` vẫn phải dùng token.
2. **Nền chip logo cAI.** Logo `/logo-dark.svg` cần nền tối ở **cả hai** theme, mà không token hiện
   có nào giữ nguyên độ tối khi đổi theme — `--primary`, `--foreground` và `--card` đều đảo chiều.
   [Sidebar](../../apps/web/src/components/workspace/Sidebar.tsx) giải quyết bằng class Tailwind
   `bg-zinc-900 dark:bg-zinc-800`, tức cũng là màu cứng. Thay vì lặp lại cách đó, task này **thêm
   một token mới** `--brand-chip` vào `styles.css` (định nghĩa tối ở cả `:root` lẫn
   `[data-theme="dark"]`) và `LoginView` dùng `var(--brand-chip)`. Không sửa `Sidebar` theo token
   mới trong task này để giữ diff nhỏ; thống nhất hai chỗ là việc của task dọn dẹp riêng.

Thành phần:

1. Logo: dùng `/logo-dark.svg` đặt trên nền tối bo góc, y hệt cách [Sidebar](../../apps/web/src/components/workspace/Sidebar.tsx) render brand header, để không phải xử lý đổi logo theo theme.
2. Trường **Tên đăng nhập**: `input type="text"`, `autoComplete="username"`.
3. Trường **Mật khẩu**: `input type="password"`, `autoComplete="current-password"`, kèm nút
   hiện/ẩn dùng icon `Eye`/`EyeOff` từ `lucide` bọc trong `MorphIcon`, theo đúng lệ của 16 component hiện có (repo không dùng `lucide-react` dù package này có trong dependency).
4. Nút **Đăng nhập** (`.btn.primary`, `type="submit"`).
5. Dải phân cách "hoặc".
6. Nút **Đăng nhập với Google** (`.btn`, `type="button"`), logo Google bằng inline SVG — không
   thêm dependency, không tải tài nguyên ngoài.
7. Nhãn mô phỏng: một khối `role="note"` **viết riêng trong `LoginView`**, nội dung lấy qua `t()`,
   ghi rõ đây là đăng nhập mô phỏng cho demo và SSO thật thuộc T05 chưa triển khai. Dùng lại cặp
   token `--amber` / `--amber-soft` cho đồng bộ hình thức với các nhãn mock khác.

   Không tái dùng [MockDataBadge](../../apps/web/src/components/common/MockDataBadge.tsx): component
   này hardcode chuỗi tiếng Việt `'Dữ liệu mô phỏng'` và `reason` mặc định, không dùng
   `useTranslation`, nên sẽ vi phạm acceptance song ngữ. I18n-hóa nó là thay đổi chạm 6 điểm sử dụng
   khác (`AgentsView`, `Inspector`, `SettingsView`, `StudioView`, `ToolsView`, `WorkspaceView`) —
   ngoài phạm vi task này, nên tách thành task riêng.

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

Dùng **một chuỗi lỗi duy nhất** cho trường hợp tài khoản không tồn tại, để thông báo không phải sửa
lại khi T05 thay phần kiểm bằng backend.

Không tuyên bố màn này "không tiết lộ tài khoản tồn tại": mật khẩu không hề được đối chiếu, nên bất
kỳ tên đăng nhập hợp lệ nào kèm 6 ký tự tùy ý cũng vào được, và người dùng dò ra danh sách tài khoản
sau vài lần thử. Điều đó chấp nhận được ở đây vì danh sách tài khoản demo vốn đã nằm công khai trong
[configs/demo-users.json](../../configs/demo-users.json) và màn này không phải cơ chế xác thực.
Chống dò tài khoản là việc của T05 ở phía backend.

Nút "Đăng nhập với Google" gọi thẳng `onSuccess(DEFAULT_DEV_USER)`, không mở popup, không gọi
mạng, không đọc biến môi trường.

`LoginView` **không gọi `fetch`** và không tham chiếu tới bất kỳ đường dẫn API nào.

### Đăng xuất

Nút Đăng xuất (icon `LogOut` từ `lucide`, bọc trong `MorphIcon`) đặt ngay dưới khối danh tính trong
[Sidebar.tsx](../../apps/web/src/components/workspace/Sidebar.tsx). Bấm nút gọi `clearSession()` và
đưa ứng dụng về màn đăng nhập. Dropdown chuyển persona hiện có **giữ nguyên**, không thay thế.

### i18n

Thêm namespace `auth.*` vào **cả hai** file [vi.ts](../../apps/web/src/i18n/locales/vi.ts) và
[en.ts](../../apps/web/src/i18n/locales/en.ts), tiếng Việt là mặc định. Không để chuỗi cứng tiếng
Việt trong JSX ngoài giá trị fallback của `t()`, đúng kiểu đang dùng trong `App.tsx` và `Sidebar.tsx`.

Chỉ thêm vào hai object là **chưa đủ**: `en.ts` khai báo `export const en: Translations`, mà
`Translations` là interface viết tay ở cuối `vi.ts`. Thiếu `auth` trong interface thì `en` sẽ lỗi
"object literal may only specify known properties". Vì vậy phải thêm đủ 16 field `auth` kiểu
`string` vào `interface Translations` trong cùng thay đổi.

Đồng thời gắn `satisfies Translations` cho object `vi`. Hiện `vi` không được gán kiểu nên interface
chỉ ràng buộc một chiều: thiếu khóa ở `vi` không ai phát hiện. Có `satisfies` thì `npm run typecheck`
tự bảo đảm acceptance 14 ở cả hai chiều, không cần script so khóa riêng. Đã kiểm: `satisfies` pass
trên `vi.ts` hiện tại, không làm lộ mismatch có sẵn nào.

## Dependency và contract

- **Không thay đổi contract.** Không thêm/sửa endpoint, schema, event hay header. `contracts/openapi.json`
  và `apps/web/src/api/schema.d.ts` giữ nguyên.
- Không thêm dependency; `apps/web/package.json` và lockfile giữ nguyên.
- Phụ thuộc mã nguồn hiện có: `DEV_PERSONAS`, `DEFAULT_DEV_USER`
  ([api/identities.ts](../../apps/web/src/api/identities.ts)), `PersonaId`
  ([types/cai-workspace.ts](../../apps/web/src/types/cai-workspace.ts)), token CSS trong
  `styles.css`, `lucide` + `MorphIcon`, `react-i18next`.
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
   hoặc mật khẩu không đúng" trong phần tử `role="alert"`; không vào workspace.
6. Submit với `user-van-hanh` và mật khẩu đủ dài: vào workspace; `localStorage.cai-session-user`
   bằng `user-van-hanh`.
7. Submit với `user-nhan-luc` và mật khẩu đủ dài: vào workspace với danh tính đó; dữ liệu trong
   workspace hiển thị theo quyền của danh tính này.
8. Bấm "Đăng nhập với Google": vào workspace với `DEFAULT_DEV_USER`. Bản thân `LoginView` không
   gọi mạng — đo bằng unit test: stub `fetch` rồi khẳng định `fetch` chưa được gọi lần nào tại thời
   điểm `onSuccess` chạy. Các request mà workspace phát sinh **sau khi** vào (`/api/health`,
   `listTasks`, `listNotifications`, `listConversations`) là hành vi bình thường và không thuộc
   tiêu chí này.
9. Bấm nút hiện mật khẩu: `type` của input đổi giữa `password` và `text`.
10. Reload trang sau khi đăng nhập: vào thẳng workspace, không hỏi lại. Tab mới hoặc mở lại trình duyệt thì
    phải đăng nhập lại (xem "Cập nhật 30/09/2026").
11. Bấm Đăng xuất trong Sidebar: về màn đăng nhập; `cai-session-user` bị xóa khỏi `localStorage`.
12. `localStorage.cai-session-user` chứa giá trị rác (ví dụ `"khong-ton-tai"`): ứng dụng hiển thị
    màn đăng nhập thay vì lỗi runtime.
13. Đổi persona bằng dropdown trong Sidebar: `cai-session-user` cập nhật theo, reload giữ đúng
    persona vừa chọn.
14. Mọi chuỗi hiển thị trên màn đăng nhập đều có khóa trong cả `vi.ts` và `en.ts`.
15. Chuyển theme tối: màn đăng nhập đọc được, không có vùng chữ trùng màu nền.
16. `LoginView.tsx` không chứa lời gọi `fetch`, không chứa cặp tên đăng nhập/mật khẩu cố định nào,
    và không chứa mã màu cứng **trừ một ngoại lệ đã đăng ký**: bốn mã hex màu thương hiệu Google
    (`#EA4335`, `#4285F4`, `#FBBC05`, `#34A853`) bên trong SVG logo Google. Xem "Ngoại lệ về màu".
17. Đang ở theme tối rồi đăng xuất: màn đăng nhập vẫn ở theme tối, không nhấp nháy sang sáng.
18. Đang ở theme tối, đăng xuất rồi đăng nhập lại: nút đổi theme trong Topbar phản ánh đúng theme
    hiện tại, bấm một lần là đổi sang sáng (không phải bấm hai lần).
19. `npm run test:e2e` pass, gồm `tests/e2e/scaffold.spec.ts` đã cập nhật và
    `tests/e2e/login.spec.ts` mới.

## Verification

Chạy từ root repo:

| Lệnh | Mục đích |
| --- | --- |
| `npm test` | Vitest: `LoginView.test.tsx`, `session.test.ts` và toàn bộ test hiện có |
| `npm run build` | `tsc --noEmit` rồi `vite build` |
| `npm run test:e2e` | **Bắt buộc.** Gate đăng nhập làm hỏng `scaffold.spec.ts`; CI chạy lệnh này ở mọi PR. Cần cổng 8000/5173 trống và `npx playwright install chromium` |

Test dự kiến viết:

- `apps/web/src/auth/session.test.ts`: `loadSession` trả `null` khi trống; trả đúng giá trị sau
  `saveSession`; trả `null` với giá trị không thuộc `DEV_PERSONAS`; `clearSession` xóa khóa;
  không ném lỗi khi `localStorage` không truy cập được.
- `apps/web/src/components/auth/LoginView.test.tsx` (Vitest + React Testing Library, đặt cạnh
  component theo lệ hiện có trong repo): phủ acceptance 2, 3, 4, 5, 6, 8, 9.
- `apps/web/src/App.test.tsx`: bổ sung `beforeEach` seed `cai-session-user` để các test hiện có
  tiếp tục kiểm workspace; thêm một test cho acceptance 1 và một test cho acceptance 12.

Playwright:

- `tests/e2e/scaffold.spec.ts` (sửa): thêm `page.addInitScript` đặt `localStorage` key
  `cai-session-user` = `user-van-hanh` trước `page.goto('/')`. Assertion giữ nguyên. Phủ acceptance 19.
- `tests/e2e/login.spec.ts` (mới): context sạch vào thẳng màn đăng nhập (acceptance 1); đăng nhập
  bằng `user-van-hanh` rồi thấy workspace (acceptance 6); reload giữ phiên (acceptance 10); bấm
  Đăng xuất về màn đăng nhập (acceptance 11).

Acceptance 7, 13, 15, 17, 18 kiểm bằng tay trên `npm run dev` (cần backend ở cổng 8000 cho phần dữ
liệu workspace); ghi evidence bằng ảnh chụp màn hình trong PR.

Không ghi kết quả của bất kỳ lệnh nào vào PR nếu chưa thực sự chạy; phần chưa chạy ghi vào mục
"Phần chưa kiểm chứng".

## Giới hạn đã biết

- **Đây không phải xác thực.** Toàn bộ kiểm tra nằm ở client và người dùng có thể bỏ qua bằng cách
  ghi thẳng vào `localStorage`. Không được trình bày task này như F24 đã hoàn thành, và không được
  dùng nó làm bằng chứng rằng SSO, RBAC hay identity mapping đã xong.
- **Chỉ nhận hai tài khoản.** `PersonaId` hiện chỉ có `user-van-hanh` và `user-nhan-luc`, trong khi
  `configs/demo-users.json` có thêm `user-khong-quyen`. Mở rộng type sẽ kéo theo `DEV_PERSONAS`,
  Sidebar và phần kiểm quyền, nên để ngoài phạm vi; `user-khong-quyen` không đăng nhập được qua
  màn này.
- **Form lộ danh sách tài khoản.** Vì mật khẩu chỉ kiểm độ dài, người dùng dò ra được các tài khoản
  demo. Chấp nhận trong phạm vi demo; danh sách này vốn đã công khai trong repo.
- **Chạm file dùng chung.** `App.tsx`, `App.test.tsx`, `Sidebar.tsx` và `tests/e2e/scaffold.spec.ts`
  là file nhiều người sửa. Diff giữ ở mức tối thiểu và phải nêu rõ trong PR.
- **Sửa một lỗi có sẵn.** Việc khởi tạo `theme` từ DOM là sửa lỗi đã tồn tại trước task này (state
  lệch DOM khi remount theo `key`). Đưa vào đây vì gate đăng nhập làm lỗi xuất hiện thêm ở luồng
  đăng xuất; nêu rõ trong PR để reviewer không phải đoán.
- Nút "Đăng nhập với Google" không thực hiện OAuth. Phải giữ nhãn mô phỏng cho đến khi có T05.

## Cập nhật 30/09/2026 — phiên theo tab, trang chủ `/workspace`

Theo yêu cầu người dùng, mở web phải vào màn đăng nhập thay vì dùng lại phiên cũ:

- Phiên lưu trong `sessionStorage` thay cho `localStorage` (cùng key `cai-session-user`). F5 giữ phiên (acceptance 10);
  tab mới hoặc mở lại trình duyệt thì về `/login`. Các chỗ ghi `localStorage` ở trên đọc là `sessionStorage`.
- Workspace chuyển từ `/` sang `/workspace`. `/` chỉ là điểm vào: chưa đăng nhập → `/login`, đã đăng nhập →
  `/workspace`. Đăng nhập không có `next` hợp lệ thì vào `/workspace`; mở `/` hoặc `/workspace` khi chưa đăng nhập
  thì về `/login` không kèm `next`. Các trang khác giữ đường dẫn cũ.

Chưa có Project Lead xác nhận.

## Kết quả review

Chưa có. Cần:

- Project Lead xác nhận màn đăng nhập mô phỏng được phép làm khi F24/T05 còn pending, và duyệt spec này.
- Team lead FE review.
- Kết quả `npm test` và `npm run build` kèm trong PR; phần kiểm bằng tay kèm evidence; phần chưa
  kiểm chứng ghi rõ.
