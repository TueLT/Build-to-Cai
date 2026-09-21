# Màn đăng nhập demo — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Dựng màn đăng nhập gác trước workspace (tên đăng nhập, mật khẩu, nút đăng nhập với Google), chạy hoàn toàn phía client trên bộ danh tính demo, kèm đăng xuất và phiên giữ qua reload.

**Architecture:** `App()` đọc phiên từ `localStorage` khi mount; phiên rỗng thì render `LoginView`, phiên có thì render `WorkspaceApp` như hiện tại. Không thêm router — giữ đúng điều hướng bằng React state của ADR 006. `LoginView` không gọi mạng; nó chỉ đối chiếu tên đăng nhập với `DEV_PERSONAS` rồi gọi `onSuccess`.

**Tech Stack:** React 19, TypeScript 7, Vite 8, Tailwind CSS 3 + CSS custom properties, `lucide` (vanilla) qua `MorphIcon`, `react-i18next`, Vitest 5 + React Testing Library, Playwright 1.63.

**Spec:** [docs/specs/008-man-dang-nhap-demo.md](../../specs/008-man-dang-nhap-demo.md)
**Branch:** `feat/man-dang-nhap` (đã tách từ `dev_fe`, đã có 3 commit tài liệu)

## Global Constraints

Mọi task đều phải tuân thủ các ràng buộc dưới đây.

- **Không thêm dependency.** `apps/web/package.json` và `package-lock.json` phải không đổi sau toàn bộ plan.
- **Không thêm router.** ADR 006 ghi router vẫn chưa chọn; điều hướng bằng React state.
- **Chỉ sửa file trong allowed paths** của spec §"Phạm vi file/module". Không đụng `apps/web/src/api/**`, `backend/**`, `contracts/**`, `configs/**`.
- **Icon:** import từ `'lucide'` rồi bọc trong `MorphIcon` (`../common/MorphIcon`). Repo **không** dùng `lucide-react` dù package có trong dependency.
- **Màu sắc:** chỉ dùng CSS custom property trong `apps/web/src/styles.css` (`--card`, `--border`, `--foreground`, `--muted-foreground`, `--secondary`, `--input`, `--ring`, `--red`, `--amber`, `--amber-soft`, `--radius-*`, `--shadow`, `--s*`, `--text-*`, và `--brand-chip` do Task 3 thêm). **Không hardcode mã hex và không dùng class màu của Tailwind** (`bg-zinc-900`, …) trong `LoginView.tsx`.
- **Ngoại lệ màu duy nhất, đã đăng ký trong spec §"Ngoại lệ về màu":** bốn thuộc tính `fill` mang mã hex thương hiệu Google (`#EA4335`, `#4285F4`, `#FBBC05`, `#34A853`) bên trong hàm `GoogleMark`. Màu thương hiệu không đổi theo theme nên không thể là token. Mọi mã màu cứng khác trong `LoginView.tsx` đều là lỗi.
- **Song ngữ:** mọi chuỗi hiển thị lấy qua `t('khóa', 'fallback tiếng Việt')` và phải có khóa trong **cả** `vi.ts` và `en.ts`.
- **Không commit credential.** Không đặt cặp tên đăng nhập/mật khẩu cố định nào trong mã nguồn, tài liệu hay test. Mật khẩu trong test dùng chuỗi bất kỳ đủ 6 ký tự.
- **Hằng số:** độ dài mật khẩu tối thiểu là `6`; khóa `localStorage` là `'cai-session-user'`.
- **Tiếng Việt** cho commit message, comment và tài liệu; giữ nguyên identifier và tên công nghệ.
- **Không có lint/formatter** trong repo — không thêm, và không chạy lệnh lint nào.
- Lệnh chạy từ **root repo**, không phải từ `apps/web`.

---

### Task 1: Module `auth/session.ts`

Module thuần TypeScript đọc/ghi/xóa phiên trong `localStorage`, không phụ thuộc React, để `App` và test dùng chung.

**Files:**
- Create: `apps/web/src/auth/session.ts`
- Test: `apps/web/src/auth/session.test.ts`

**Interfaces:**
- Consumes: `DEV_PERSONAS` từ `apps/web/src/api/identities.ts` (kiểu `Record<PersonaId, Persona>`); `PersonaId` từ `apps/web/src/types/cai-workspace.ts` (union `'user-van-hanh' | 'user-nhan-luc'`).
- Produces:
  - `SESSION_STORAGE_KEY: string` — hằng `'cai-session-user'`
  - `loadSession(): PersonaId | null`
  - `saveSession(id: PersonaId): void`
  - `clearSession(): void`

- [ ] **Step 1: Viết test thất bại**

Tạo `apps/web/src/auth/session.test.ts`:

```ts
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { SESSION_STORAGE_KEY, clearSession, loadSession, saveSession } from './session';

describe('auth/session', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it('trả null khi chưa có phiên', () => {
    expect(loadSession()).toBeNull();
  });

  it('đọc lại đúng giá trị vừa lưu', () => {
    saveSession('user-nhan-luc');
    expect(window.localStorage.getItem(SESSION_STORAGE_KEY)).toBe('user-nhan-luc');
    expect(loadSession()).toBe('user-nhan-luc');
  });

  it('bỏ qua giá trị không thuộc danh sách danh tính demo', () => {
    window.localStorage.setItem(SESSION_STORAGE_KEY, 'khong-ton-tai');
    expect(loadSession()).toBeNull();
  });

  it('xóa phiên', () => {
    saveSession('user-van-hanh');
    clearSession();
    expect(loadSession()).toBeNull();
    expect(window.localStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
  });

  it('không ném lỗi khi localStorage không truy cập được', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('storage bị chặn');
    });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('storage bị chặn');
    });
    vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(() => {
      throw new Error('storage bị chặn');
    });

    expect(loadSession()).toBeNull();
    expect(() => saveSession('user-van-hanh')).not.toThrow();
    expect(() => clearSession()).not.toThrow();
  });
});
```

Lưu ý: `vite.config.ts` đặt `restoreMocks: true` nên `vi.spyOn` tự khôi phục sau mỗi test, không cần dọn tay.

- [ ] **Step 2: Chạy test để xác nhận nó fail**

```bash
npm test -- src/auth/session.test.ts
```

Expected: FAIL — không resolve được module `./session`.

- [ ] **Step 3: Viết implementation tối thiểu**

Tạo `apps/web/src/auth/session.ts`:

```ts
/**
 * Phiên đăng nhập demo, lưu hoàn toàn ở client.
 *
 * Đây **không** phải xác thực: nó chỉ ghi nhớ danh tính demo đang chọn để workspace gửi kèm
 * header `X-Dev-User`. SSO thật thuộc T05; xóa module này khi T05 hoàn thành.
 */

import { DEV_PERSONAS } from '../api/identities';
import type { PersonaId } from '../types/cai-workspace';

export const SESSION_STORAGE_KEY = 'cai-session-user';

function isPersonaId(value: unknown): value is PersonaId {
  return typeof value === 'string' && Object.prototype.hasOwnProperty.call(DEV_PERSONAS, value);
}

/** Trả null khi chưa có phiên, giá trị lạ, hoặc localStorage không truy cập được. */
export function loadSession(): PersonaId | null {
  try {
    const raw = window.localStorage.getItem(SESSION_STORAGE_KEY);
    return isPersonaId(raw) ? raw : null;
  } catch {
    return null;
  }
}

export function saveSession(id: PersonaId): void {
  try {
    window.localStorage.setItem(SESSION_STORAGE_KEY, id);
  } catch {
    // Chế độ riêng tư hoặc storage bị chặn: bỏ qua, phiên chỉ sống trong bộ nhớ.
  }
}

export function clearSession(): void {
  try {
    window.localStorage.removeItem(SESSION_STORAGE_KEY);
  } catch {
    // Như trên.
  }
}
```

- [ ] **Step 4: Chạy test để xác nhận pass**

```bash
npm test -- src/auth/session.test.ts
```

Expected: PASS, 5 test.

- [ ] **Step 5: Commit**

```bash
git add apps/web/src/auth/session.ts apps/web/src/auth/session.test.ts
git commit -m "feat(auth): module lưu phiên đăng nhập demo trong localStorage

Đọc/ghi/xóa danh tính demo qua khóa cai-session-user. Giá trị không thuộc
DEV_PERSONAS bị coi là không có phiên; mọi truy cập localStorage bọc
try/catch để chế độ riêng tư không làm vỡ ứng dụng.

Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>"
```

---

### Task 2: Khóa i18n `auth.*`

Thêm namespace `auth` vào cả hai locale trước khi viết component, để `LoginView` có khóa mà dùng.

**Files:**
- Modify: `apps/web/src/i18n/locales/vi.ts`
- Modify: `apps/web/src/i18n/locales/en.ts`

**Interfaces:**
- Produces: các khóa `auth.title`, `auth.subtitle`, `auth.username`, `auth.usernamePlaceholder`, `auth.password`, `auth.showPassword`, `auth.hidePassword`, `auth.submit`, `auth.or`, `auth.google`, `auth.errorUsernameRequired`, `auth.errorPasswordTooShort`, `auth.errorInvalidCredentials`, `auth.mockTitle`, `auth.mockBody`, `auth.logout` (16 khóa). Task 3 và Task 5 dùng đúng các khóa này.
- Produces: `interface Translations` có thêm nhánh `auth`; object `vi` được gắn `satisfies Translations`.

**Bắt buộc đọc trước khi làm:** `en.ts` khai báo `export const en: Translations`, và `Translations` là interface **viết tay** ở cuối `vi.ts` (dòng 52). Nếu chỉ thêm `auth` vào hai object mà không thêm vào interface, `npm run typecheck` sẽ fail ở `en.ts` với lỗi "object literal may only specify known properties". Step 3 xử lý việc này.

- [ ] **Step 1: Thêm khối `auth` vào `vi.ts`**

Trong `apps/web/src/i18n/locales/vi.ts`, thêm khối sau vào cuối object `vi`, ngay sau khối `conversation` (giữ dấu phẩy sau `}` của `conversation`):

```ts
  auth: {
    title: 'Đăng nhập',
    subtitle: 'cAI Workspace',
    username: 'Tên đăng nhập',
    usernamePlaceholder: 'user-van-hanh',
    password: 'Mật khẩu',
    showPassword: 'Hiện mật khẩu',
    hidePassword: 'Ẩn mật khẩu',
    submit: 'Đăng nhập',
    or: 'hoặc',
    google: 'Đăng nhập với Google',
    errorUsernameRequired: 'Vui lòng nhập tên đăng nhập',
    errorPasswordTooShort: 'Mật khẩu tối thiểu 6 ký tự',
    errorInvalidCredentials: 'Tên đăng nhập hoặc mật khẩu không đúng',
    mockTitle: 'Đăng nhập mô phỏng',
    mockBody:
      'Màn này chỉ phục vụ demo: mật khẩu không được đối chiếu và không có OAuth thật. Đăng nhập doanh nghiệp thuộc T05, chưa triển khai.',
    logout: 'Đăng xuất',
  },
```

- [ ] **Step 2: Thêm khối `auth` tương ứng vào `en.ts`**

Trong `apps/web/src/i18n/locales/en.ts`, cùng vị trí (sau khối `conversation`):

```ts
  auth: {
    title: 'Sign in',
    subtitle: 'cAI Workspace',
    username: 'Username',
    usernamePlaceholder: 'user-van-hanh',
    password: 'Password',
    showPassword: 'Show password',
    hidePassword: 'Hide password',
    submit: 'Sign in',
    or: 'or',
    google: 'Sign in with Google',
    errorUsernameRequired: 'Please enter a username',
    errorPasswordTooShort: 'Password must be at least 6 characters',
    errorInvalidCredentials: 'Incorrect username or password',
    mockTitle: 'Simulated sign-in',
    mockBody:
      'Demo only: the password is not verified and there is no real OAuth. Enterprise sign-in belongs to T05 and is not implemented.',
    logout: 'Sign out',
  },
```

- [ ] **Step 3: Thêm `auth` vào `interface Translations` và gắn `satisfies` cho `vi`**

a) Trong `apps/web/src/i18n/locales/vi.ts`, thêm nhánh sau vào **cuối `interface Translations`**, ngay trước dấu `}` đóng interface (sau nhánh `conversation?`):

```ts
  auth: {
    title: string;
    subtitle: string;
    username: string;
    usernamePlaceholder: string;
    password: string;
    showPassword: string;
    hidePassword: string;
    submit: string;
    or: string;
    google: string;
    errorUsernameRequired: string;
    errorPasswordTooShort: string;
    errorInvalidCredentials: string;
    mockTitle: string;
    mockBody: string;
    logout: string;
  };
```

b) Gắn `satisfies` cho object `vi`. Dòng đóng object (dòng `};` ngay trước `export interface Translations`) đổi từ:

```ts
};
```

thành:

```ts
} satisfies Translations;
```

Lý do: `vi` hiện không được gán kiểu, nên interface chỉ ràng buộc `en`. Có `satisfies` thì compiler bảo đảm acceptance 14 ở cả hai chiều và không cần script so khóa thủ công. Đã kiểm trước: `satisfies` pass trên `vi.ts` hiện tại, không làm lộ mismatch có sẵn nào.

- [ ] **Step 4: Kiểm tra type**

```bash
npm run typecheck
```

Expected: PASS. Đây chính là phép kiểm cho acceptance 14 — thiếu khóa ở `vi` hay ở `en` đều làm bước này fail.

- [ ] **Step 5: Commit**

```bash
git add apps/web/src/i18n/locales/vi.ts apps/web/src/i18n/locales/en.ts
git commit -m "feat(i18n): thêm namespace auth cho màn đăng nhập

16 khóa cho form đăng nhập, thông báo lỗi, nhãn mô phỏng và nút đăng xuất,
có đủ ở cả vi và en. Thêm nhánh auth vào interface Translations vì en.ts
được gán kiểu này, và gắn satisfies Translations cho object vi để compiler
kiểm khóa theo cả hai chiều thay vì chỉ một chiều như trước.

Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>"
```

---

### Task 3: Component `LoginView`

Màn đăng nhập: form, validation, nút Google, nhãn mô phỏng. Không gọi mạng.

**Files:**
- Create: `apps/web/src/components/auth/LoginView.tsx`
- Test: `apps/web/src/components/auth/LoginView.test.tsx`
- Modify: `apps/web/src/styles.css` (thêm token `--brand-chip` vào 2 khối theme, và 3 class ở cuối file)

**Interfaces:**
- Consumes: `DEV_PERSONAS`, `DEFAULT_DEV_USER` từ `../../api/identities`; `PersonaId` từ `../../types/cai-workspace`; `MorphIcon` từ `../common/MorphIcon`; `Eye`, `EyeOff` từ `'lucide'`; khóa `auth.*` từ Task 2.
- Produces: `export const LoginView: React.FC<{ onSuccess: (principalId: PersonaId) => void }>`. Task 4 render component này và truyền `onSuccess`.

- [ ] **Step 1: Viết test thất bại**

Tạo `apps/web/src/components/auth/LoginView.test.tsx`:

```tsx
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { LoginView } from './LoginView';

/** Mật khẩu bất kỳ đủ 6 ký tự; màn này không đối chiếu mật khẩu nên không có credential thật. */
const MAT_KHAU_DU_DAI = 'abcdef';

function renderLogin() {
  const onSuccess = vi.fn();
  render(<LoginView onSuccess={onSuccess} />);
  return { onSuccess };
}

function submitForm(username: string, password: string) {
  fireEvent.change(screen.getByLabelText('Tên đăng nhập'), { target: { value: username } });
  fireEvent.change(screen.getByLabelText('Mật khẩu'), { target: { value: password } });
  fireEvent.click(screen.getByRole('button', { name: 'Đăng nhập' }));
}

describe('LoginView', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it('hiển thị đủ thành phần của màn đăng nhập', () => {
    renderLogin();
    expect(screen.getByLabelText('Tên đăng nhập')).toBeVisible();
    expect(screen.getByLabelText('Mật khẩu')).toBeVisible();
    expect(screen.getByRole('button', { name: 'Hiện mật khẩu' })).toBeVisible();
    expect(screen.getByRole('button', { name: 'Đăng nhập' })).toBeVisible();
    expect(screen.getByRole('button', { name: 'Đăng nhập với Google' })).toBeVisible();
    expect(screen.getByRole('note')).toHaveTextContent('Đăng nhập mô phỏng');
  });

  it('báo lỗi khi tên đăng nhập để trống', () => {
    const { onSuccess } = renderLogin();
    submitForm('   ', MAT_KHAU_DU_DAI);
    expect(screen.getByRole('alert')).toHaveTextContent('Vui lòng nhập tên đăng nhập');
    expect(onSuccess).not.toHaveBeenCalled();
  });

  it('báo lỗi khi mật khẩu ngắn hơn 6 ký tự', () => {
    const { onSuccess } = renderLogin();
    submitForm('user-van-hanh', 'abc');
    expect(screen.getByRole('alert')).toHaveTextContent('Mật khẩu tối thiểu 6 ký tự');
    expect(onSuccess).not.toHaveBeenCalled();
  });

  it('báo lỗi khi tên đăng nhập không thuộc danh tính demo', () => {
    const { onSuccess } = renderLogin();
    submitForm('khong-ton-tai', MAT_KHAU_DU_DAI);
    expect(screen.getByRole('alert')).toHaveTextContent('Tên đăng nhập hoặc mật khẩu không đúng');
    expect(onSuccess).not.toHaveBeenCalled();
  });

  it('đăng nhập thành công với danh tính demo hợp lệ', () => {
    const { onSuccess } = renderLogin();
    submitForm('  user-nhan-luc  ', MAT_KHAU_DU_DAI);
    expect(onSuccess).toHaveBeenCalledWith('user-nhan-luc');
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('nút Google đăng nhập bằng danh tính mặc định và không gọi mạng', () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    const { onSuccess } = renderLogin();

    fireEvent.click(screen.getByRole('button', { name: 'Đăng nhập với Google' }));

    expect(onSuccess).toHaveBeenCalledWith('user-van-hanh');
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('nút hiện mật khẩu đổi type của ô nhập', () => {
    renderLogin();
    const password = screen.getByLabelText('Mật khẩu');
    expect(password).toHaveAttribute('type', 'password');

    fireEvent.click(screen.getByRole('button', { name: 'Hiện mật khẩu' }));
    expect(password).toHaveAttribute('type', 'text');

    fireEvent.click(screen.getByRole('button', { name: 'Ẩn mật khẩu' }));
    expect(password).toHaveAttribute('type', 'password');
  });

  it('đánh dấu aria-invalid đúng ô đang lỗi', () => {
    renderLogin();
    submitForm('user-van-hanh', 'abc');
    expect(screen.getByLabelText('Mật khẩu')).toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByLabelText('Tên đăng nhập')).not.toHaveAttribute('aria-invalid', 'true');
  });
});
```

- [ ] **Step 2: Chạy test để xác nhận nó fail**

```bash
npm test -- src/components/auth/LoginView.test.tsx
```

Expected: FAIL — không resolve được module `./LoginView`.

- [ ] **Step 3: Thêm token `--brand-chip` và class layout vào `styles.css`**

a) Thêm token nền chip logo. Logo `/logo-dark.svg` cần nền tối ở **cả hai** theme, mà không token hiện có nào giữ được độ tối khi đổi theme (`--primary`, `--foreground`, `--card` đều đảo chiều). Thêm dòng sau vào khối `:root`, ngay dưới dòng `--connector: #b1b5bc;`:

```css
  --brand-chip: oklch(.205 0 0);
```

và dòng tương ứng vào khối `[data-theme="dark"]`, ngay dưới dòng `--connector: #676b73;`:

```css
  --brand-chip: oklch(.23 0 0);
```

b) Thêm vào **cuối** `apps/web/src/styles.css`:

```css
/* --- Màn đăng nhập demo (SPEC 008) --- */
.login-shell {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: var(--s6);
  background: var(--background);
}
.login-card {
  width: 100%;
  max-width: 380px;
  padding: var(--s8) var(--s6);
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow);
}
.btn.block {
  width: 100%;
  height: 38px;
}
```

`.btn.block` cần đặt sau định nghĩa `.btn` (dòng 196) để ghi đè `height`; đặt ở cuối file là thỏa.

- [ ] **Step 4: Viết implementation**

Tạo `apps/web/src/components/auth/LoginView.tsx`:

```tsx
import React, { useId, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Eye, EyeOff } from 'lucide';
import { MorphIcon } from '../common/MorphIcon';
import { DEFAULT_DEV_USER, DEV_PERSONAS } from '../../api/identities';
import type { PersonaId } from '../../types/cai-workspace';

/**
 * Màn đăng nhập mô phỏng cho demo (SPEC 008).
 *
 * Không phải xác thực: mật khẩu chỉ được kiểm độ dài, tên đăng nhập đối chiếu với danh sách
 * danh tính demo ở client. Component này **không gọi mạng**. Thay bằng SSO thật khi T05 xong.
 */

const MIN_PASSWORD_LENGTH = 6;

type ErrorField = 'username' | 'password';

interface LoginViewProps {
  onSuccess: (principalId: PersonaId) => void;
}

/** Logo Google vẽ inline để không thêm dependency và không tải tài nguyên ngoài. */
function GoogleMark() {
  return (
    <svg width="16" height="16" viewBox="0 0 48 48" aria-hidden="true" focusable="false">
      <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
      <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
      <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
      <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
    </svg>
  );
}

export const LoginView: React.FC<LoginViewProps> = ({ onSuccess }) => {
  const { t } = useTranslation();
  const usernameId = useId();
  const passwordId = useId();
  const usernameRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<{ field: ErrorField; message: string } | null>(null);

  const fail = (field: ErrorField, message: string) => {
    setError({ field, message });
    (field === 'username' ? usernameRef : passwordRef).current?.focus();
  };

  const handleSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const name = username.trim();

    if (!name) {
      fail('username', t('auth.errorUsernameRequired', 'Vui lòng nhập tên đăng nhập'));
      return;
    }
    if (password.length < MIN_PASSWORD_LENGTH) {
      fail('password', t('auth.errorPasswordTooShort', 'Mật khẩu tối thiểu 6 ký tự'));
      return;
    }
    if (!Object.prototype.hasOwnProperty.call(DEV_PERSONAS, name)) {
      fail('username', t('auth.errorInvalidCredentials', 'Tên đăng nhập hoặc mật khẩu không đúng'));
      return;
    }

    setError(null);
    onSuccess(name as PersonaId);
  };

  const inputClass = (field: ErrorField) =>
    `w-full h-[38px] px-2.5 rounded-[var(--radius-md)] bg-[var(--background)] text-[var(--foreground)] border ${
      error?.field === field ? 'border-[var(--red)]' : 'border-[var(--input)]'
    } focus:outline-none focus:ring-1 focus:ring-[var(--ring)] transition-colors`;

  return (
    <div className="login-shell">
      <div className="login-card">
        <div className="flex items-center gap-2.5 mb-6">
          <img
            src="/logo-dark.svg"
            alt="cAI Workspace"
            className="w-9 h-9 flex-none rounded-lg bg-[var(--brand-chip)] p-1.5"
          />
          <div className="min-w-0">
            <div className="text-[var(--text-lg)] font-semibold leading-tight text-[var(--foreground)]">
              {t('auth.title', 'Đăng nhập')}
            </div>
            <div className="text-[var(--text-sm)] text-[var(--muted-foreground)] leading-tight">
              {t('auth.subtitle', 'cAI Workspace')}
            </div>
          </div>
        </div>

        <form onSubmit={handleSubmit} noValidate>
          <label
            htmlFor={usernameId}
            className="block mb-1.5 text-[var(--text-sm)] font-medium text-[var(--foreground)]"
          >
            {t('auth.username', 'Tên đăng nhập')}
          </label>
          <input
            id={usernameId}
            ref={usernameRef}
            type="text"
            autoComplete="username"
            placeholder={t('auth.usernamePlaceholder', 'user-van-hanh')}
            value={username}
            onChange={(event) => setUsername(event.target.value)}
            aria-invalid={error?.field === 'username' ? true : undefined}
            className={inputClass('username')}
          />

          <label
            htmlFor={passwordId}
            className="block mt-4 mb-1.5 text-[var(--text-sm)] font-medium text-[var(--foreground)]"
          >
            {t('auth.password', 'Mật khẩu')}
          </label>
          <div className="relative">
            <input
              id={passwordId}
              ref={passwordRef}
              type={showPassword ? 'text' : 'password'}
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              aria-invalid={error?.field === 'password' ? true : undefined}
              className={`${inputClass('password')} pr-9`}
            />
            <button
              type="button"
              onClick={() => setShowPassword((value) => !value)}
              aria-label={
                showPassword ? t('auth.hidePassword', 'Ẩn mật khẩu') : t('auth.showPassword', 'Hiện mật khẩu')
              }
              className="absolute right-1 top-1/2 -translate-y-1/2 icon-button"
            >
              <MorphIcon icon={showPassword ? EyeOff : Eye} size={15} />
            </button>
          </div>

          {error && (
            <p
              role="alert"
              className="mt-2 text-[var(--text-sm)] text-[var(--red)]"
            >
              {error.message}
            </p>
          )}

          <button type="submit" className="btn primary block mt-5">
            {t('auth.submit', 'Đăng nhập')}
          </button>
        </form>

        <div className="flex items-center gap-2 my-4 text-[var(--text-xs)] text-[var(--muted-foreground)]">
          <span className="flex-1 h-px bg-[var(--border)]" />
          <span>{t('auth.or', 'hoặc')}</span>
          <span className="flex-1 h-px bg-[var(--border)]" />
        </div>

        <button type="button" className="btn block" onClick={() => onSuccess(DEFAULT_DEV_USER)}>
          <GoogleMark />
          {t('auth.google', 'Đăng nhập với Google')}
        </button>

        <div
          role="note"
          className="mt-6 p-2.5 rounded-lg border border-[var(--amber)]/30 bg-[var(--amber-soft)]/60 text-[11px] leading-relaxed text-[var(--foreground)]"
        >
          <span className="font-semibold text-[var(--amber)]">
            {t('auth.mockTitle', 'Đăng nhập mô phỏng')}
          </span>
          <span> — </span>
          <span>
            {t(
              'auth.mockBody',
              'Màn này chỉ phục vụ demo: mật khẩu không được đối chiếu và không có OAuth thật. Đăng nhập doanh nghiệp thuộc T05, chưa triển khai.'
            )}
          </span>
        </div>
      </div>
    </div>
  );
};
```

- [ ] **Step 5: Chạy test để xác nhận pass**

```bash
npm test -- src/components/auth/LoginView.test.tsx
```

Expected: PASS, 8 test.

- [ ] **Step 6: Kiểm tra acceptance 16 bằng lệnh**

Ngoại lệ duy nhất được phép là bốn `fill` màu thương hiệu Google. Lệnh dưới đây loại đúng bốn dòng đó rồi kiểm phần còn lại:

```bash
grep -nE "#[0-9a-fA-F]{3,8}|bg-zinc|text-zinc|fetch\(" apps/web/src/components/auth/LoginView.tsx | grep -v 'fill="#'
```

Expected: **không in ra gì** (exit code 1). Có bất kỳ dòng nào là vi phạm acceptance 16.

Kiểm riêng rằng ngoại lệ đúng bằng 4 dòng, không hơn:

```bash
grep -c 'fill="#' apps/web/src/components/auth/LoginView.tsx
```

Expected: `4`.

- [ ] **Step 7: Commit**

```bash
git add apps/web/src/components/auth/LoginView.tsx apps/web/src/components/auth/LoginView.test.tsx apps/web/src/styles.css
git commit -m "feat(auth): màn đăng nhập demo với form và nút Google

Form tên đăng nhập/mật khẩu đối chiếu danh tính demo ở client, nút hiện/ẩn
mật khẩu, nút đăng nhập với Google dùng danh tính mặc định. Không gọi mạng,
chuỗi lấy qua i18n.

Màu lấy hết từ token, kèm token mới --brand-chip cho nền logo vì không token
nào hiện có giữ độ tối ở cả hai theme. Ngoại lệ duy nhất là bốn mã màu
thương hiệu Google trong SVG logo, đã đăng ký trong spec.

Kèm nhãn role=note nói rõ đây là đăng nhập mô phỏng, SSO thật thuộc T05.

Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>"
```

---

### Task 4: Gate đăng nhập trong `App.tsx` và sửa vòng đời theme

Đây là task chạm file dùng chung; giữ diff nhỏ nhất có thể.

**Files:**
- Modify: `apps/web/src/App.tsx`
- Modify: `apps/web/src/App.test.tsx`

**Interfaces:**
- Consumes: `LoginView` (Task 3); `clearSession`, `loadSession`, `saveSession`, `SESSION_STORAGE_KEY` (Task 1).
- Produces: `WorkspaceApp` nhận thêm prop `onLogout: () => void`. Task 5 tiêu thụ prop này qua `Sidebar`.

- [ ] **Step 1: Viết test thất bại cho gate**

Trong `apps/web/src/App.test.tsx`:

a) Thêm `beforeEach` vào import từ `vitest` và thêm import session, ngay sau các import hiện có:

```ts
import { SESSION_STORAGE_KEY } from './auth/session';
```

Dòng import vitest hiện là `import { describe, expect, it, vi } from 'vitest';` → đổi thành:

```ts
import { beforeEach, describe, expect, it, vi } from 'vitest';
```

b) Thêm ngay sau khai báo `function openTasksPage() { ... }`:

```ts
/**
 * Các test dưới đây kiểm workspace, nên seed sẵn phiên để không dừng ở màn đăng nhập.
 * Gate đăng nhập được kiểm riêng trong describe "Gate đăng nhập".
 */
beforeEach(() => {
  window.localStorage.clear();
  window.localStorage.setItem(SESSION_STORAGE_KEY, 'user-van-hanh');
});
```

c) Thêm describe mới vào **cuối file**:

```tsx
describe('Gate đăng nhập', () => {
  it('hiện màn đăng nhập khi chưa có phiên', () => {
    window.localStorage.clear();
    stubFetch(defaultRoutes);
    render(<App />);

    expect(screen.getByLabelText('Tên đăng nhập')).toBeVisible();
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('coi phiên có giá trị lạ như chưa đăng nhập', () => {
    window.localStorage.setItem(SESSION_STORAGE_KEY, 'khong-ton-tai');
    stubFetch(defaultRoutes);
    render(<App />);

    expect(screen.getByLabelText('Tên đăng nhập')).toBeVisible();
  });

  it('đăng nhập xong thì vào workspace và ghi phiên', async () => {
    window.localStorage.clear();
    stubFetch(defaultRoutes);
    render(<App />);

    fireEvent.change(screen.getByLabelText('Tên đăng nhập'), {
      target: { value: 'user-van-hanh' },
    });
    fireEvent.change(screen.getByLabelText('Mật khẩu'), { target: { value: 'abcdef' } });
    fireEvent.click(screen.getByRole('button', { name: 'Đăng nhập' }));

    expect(await screen.findByText('API sẵn sàng')).toBeVisible();
    expect(window.localStorage.getItem(SESSION_STORAGE_KEY)).toBe('user-van-hanh');
  });
});
```

- [ ] **Step 2: Chạy test để xác nhận nó fail**

```bash
npm test -- src/App.test.tsx
```

Expected: FAIL — 3 test mới trong "Gate đăng nhập" fail vì `App` vẫn render thẳng workspace (không tìm thấy label 'Tên đăng nhập').

- [ ] **Step 3: Sửa `App.tsx` — thêm gate**

a) Thêm vào khối import (sau dòng `import { DEFAULT_DEV_USER, DEV_PERSONAS } from './api/identities';`):

```ts
import { clearSession, loadSession, saveSession } from './auth/session';
import { LoginView } from './components/auth/LoginView';
```

b) Thay toàn bộ hàm `App` hiện tại:

```tsx
export default function App() {
  const [devUser, setDevUser] = useState<PersonaId>(DEFAULT_DEV_USER);
  return <WorkspaceApp key={devUser} devUser={devUser} setDevUser={setDevUser} />;
}
```

bằng:

```tsx
export default function App() {
  // Phiên đăng nhập demo; null nghĩa là chưa đăng nhập. SSO thật chờ T05.
  const [session, setSession] = useState<PersonaId | null>(() => loadSession());

  // Dùng chung cho đăng nhập và cho việc đổi danh tính trong Sidebar, để phiên không lệch devUser.
  const handleSelectUser = useCallback((principalId: PersonaId) => {
    saveSession(principalId);
    setSession(principalId);
  }, []);

  const handleLogout = useCallback(() => {
    clearSession();
    setSession(null);
    // Cố ý không đụng data-theme: màn đăng nhập giữ nguyên theme đang dùng.
  }, []);

  if (session === null) {
    return <LoginView onSuccess={handleSelectUser} />;
  }

  return (
    <WorkspaceApp
      key={session}
      devUser={session}
      setDevUser={handleSelectUser}
      onLogout={handleLogout}
    />
  );
}
```

c) Đổi chữ ký `WorkspaceApp`:

```tsx
function WorkspaceApp({ devUser, setDevUser }: { devUser: PersonaId; setDevUser: (user: PersonaId) => void }) {
```

thành:

```tsx
function WorkspaceApp({
  devUser,
  setDevUser,
  onLogout,
}: {
  devUser: PersonaId;
  setDevUser: (user: PersonaId) => void;
  onLogout: () => void;
}) {
```

d) Sửa khởi tạo theme. Dòng hiện tại:

```tsx
  const [theme, setTheme] = useState<'light' | 'dark'>('light');
```

thành:

```tsx
  // Đọc từ DOM thay vì hằng số: WorkspaceApp remount theo `key` nên state sẽ lệch khỏi
  // data-theme mà toggleTheme đã ghi (đổi danh tính, đăng xuất rồi đăng nhập lại).
  const [theme, setTheme] = useState<'light' | 'dark'>(() =>
    document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light'
  );
```

e) **Chưa** truyền `onLogout` xuống `<Sidebar />` trong task này. `Sidebar` chưa khai báo prop đó nên truyền vào bây giờ sẽ lỗi type; Task 5 thêm cả prop lẫn dòng truyền.

`WorkspaceApp` nhận `onLogout` mà chưa dùng ở task này là hợp lệ: `apps/web/tsconfig.json` bật `strict` nhưng **không** bật `noUnusedLocals` hay `noUnusedParameters`, nên typecheck vẫn pass.

- [ ] **Step 4: Chạy typecheck**

```bash
npm run typecheck
```

Expected: PASS.

- [ ] **Step 5: Chạy test hành vi**

```bash
npm test -- src/App.test.tsx
```

Expected: PASS toàn bộ, gồm 3 test mới của "Gate đăng nhập" và các test cũ (health, task list, đổi danh tính, 403).

- [ ] **Step 6: Commit**

```bash
git add apps/web/src/App.tsx apps/web/src/App.test.tsx
git commit -m "feat(auth): gate màn đăng nhập trước workspace

App đọc phiên từ localStorage khi mount; chưa có phiên thì render LoginView,
có phiên thì render WorkspaceApp như cũ. Đổi danh tính trong Sidebar cũng đi
qua cùng một handler nên phiên không lệch devUser. Không thêm router.

Kèm sửa một lỗi có sẵn: state theme khởi tạo cứng 'light' trong khi
toggleTheme ghi thẳng vào documentElement, nên mỗi lần WorkspaceApp remount
theo key thì state lệch DOM. Đổi sang đọc data-theme khi mount.

App.test.tsx seed sẵn phiên cho các test workspace và thêm describe riêng
cho gate đăng nhập.

Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>"
```

---

### Task 5: Nút Đăng xuất trong Sidebar

**Files:**
- Modify: `apps/web/src/components/workspace/Sidebar.tsx`
- Test: `apps/web/src/App.test.tsx` (thêm 1 test vào describe "Gate đăng nhập" đã có)

**Interfaces:**
- Consumes: prop `onLogout: () => void` từ `WorkspaceApp` (Task 4); khóa `auth.logout` (Task 2).
- Produces: `SidebarProps` có thêm `onLogout: () => void`.

- [ ] **Step 1: Viết test thất bại**

Thêm vào cuối describe `'Gate đăng nhập'` trong `apps/web/src/App.test.tsx`:

```tsx
  it('đăng xuất đưa về màn đăng nhập và xóa phiên', async () => {
    stubFetch(defaultRoutes);
    render(<App />);
    await screen.findByText('API sẵn sàng');

    fireEvent.click(screen.getByRole('button', { name: 'Đăng xuất' }));

    expect(screen.getByLabelText('Tên đăng nhập')).toBeVisible();
    expect(window.localStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
  });
```

- [ ] **Step 2: Chạy test để xác nhận nó fail**

```bash
npm test -- src/App.test.tsx
```

Expected: FAIL — không tìm thấy button tên 'Đăng xuất'.

- [ ] **Step 3: Thêm nút vào `Sidebar.tsx`**

a) Thêm `LogOut` vào import icon. Dòng hiện tại:

```tsx
import { LayoutGrid, CheckSquare, Users, Cpu, Wrench, Settings, Search, ChevronDown } from 'lucide';
```

thành:

```tsx
import { LayoutGrid, CheckSquare, Users, Cpu, Wrench, Settings, Search, ChevronDown, LogOut } from 'lucide';
```

b) Thêm vào `interface SidebarProps`, ngay sau dòng `onSelectPersona: (personaId: PersonaId) => void;`:

```tsx
  /** Xóa phiên đăng nhập demo và quay lại màn đăng nhập. */
  onLogout: () => void;
```

c) Thêm `onLogout` vào danh sách destructure của component, ngay sau `onSelectPersona,`:

```tsx
  onLogout,
```

d) Thêm nút ngay **sau** thẻ đóng `/>` của `<Dropdown<PersonaId> ... />` và **trước** thẻ đóng `</div>` của khối "Team / Organization info":

```tsx
        <button
          type="button"
          onClick={onLogout}
          className="flex items-center gap-2 w-full mt-1.5 px-2 py-1.5 rounded-lg text-xs text-[var(--muted-foreground)] hover:bg-[var(--secondary)] hover:text-[var(--foreground)] transition-colors cursor-pointer focus:outline-none focus:ring-1 focus:ring-[var(--ring)]"
        >
          <MorphIcon icon={LogOut} size={14} />
          <span>{t('auth.logout', 'Đăng xuất')}</span>
        </button>
```

e) Truyền prop trong `App.tsx` (Task 4 cố ý để lại việc này). Trong JSX `<Sidebar ... />`, thêm một dòng ngay sau `onSelectPersona={setDevUser}`:

```tsx
        onLogout={onLogout}
```

- [ ] **Step 4: Chạy test và typecheck**

```bash
npm test -- src/App.test.tsx
```

Expected: PASS toàn bộ, gồm test đăng xuất mới.

```bash
npm run typecheck
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add apps/web/src/components/workspace/Sidebar.tsx apps/web/src/App.tsx apps/web/src/App.test.tsx
git commit -m "feat(auth): nút đăng xuất trong Sidebar

Đặt dưới khối danh tính, xóa phiên và đưa về màn đăng nhập. Dropdown chuyển
persona giữ nguyên, không thay thế.

Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>"
```

---

### Task 6: Sửa E2E hiện có và thêm E2E cho luồng đăng nhập

Gate đăng nhập làm `scaffold.spec.ts` hỏng cả hai assertion; CI chạy `npm run test:e2e` ở mọi PR nên đây là việc bắt buộc, không phải tùy chọn.

**Files:**
- Modify: `tests/e2e/scaffold.spec.ts`
- Create: `tests/e2e/login.spec.ts`

**Interfaces:**
- Consumes: khóa `localStorage` `'cai-session-user'` (Task 1); nhãn UI 'Tên đăng nhập', 'Mật khẩu', 'Đăng nhập', 'Đăng xuất' (Task 2, 3, 5).
- Produces: không có; đây là task kiểm chứng.

**Điều kiện chạy:** cổng 8000 và 5173 phải trống; cần `npx playwright install chromium` một lần. Playwright tự khởi động backend (uvicorn) và Vite theo `playwright.config.ts`.

- [ ] **Step 1: Chạy E2E hiện tại để thấy nó hỏng**

```bash
npm run test:e2e
```

Expected: FAIL ở `scaffold.spec.ts` — timeout chờ response `/api/health` (ứng dụng dừng ở màn đăng nhập nên không gọi health). Ghi lại thông báo lỗi để đối chiếu.

- [ ] **Step 2: Sửa `scaffold.spec.ts` — seed phiên trước khi mở trang**

Trong `tests/e2e/scaffold.spec.ts`, thêm khối `addInitScript` ngay sau dòng `page.on('pageerror', ...)` và **trước** dòng tạo `const response = ...`:

```ts
  // Test này kiểm FE nối BE thật, không kiểm màn đăng nhập. Seed phiên demo để qua gate
  // đăng nhập (SPEC 008); luồng đăng nhập có spec riêng ở login.spec.ts.
  await page.addInitScript(() => {
    window.localStorage.setItem('cai-session-user', 'user-van-hanh');
  });
```

File sau khi sửa:

```ts
import { expect, test } from '@playwright/test';

test('React kết nối FastAPI thật qua Vite proxy', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  // Test này kiểm FE nối BE thật, không kiểm màn đăng nhập. Seed phiên demo để qua gate
  // đăng nhập (SPEC 008); luồng đăng nhập có spec riêng ở login.spec.ts.
  await page.addInitScript(() => {
    window.localStorage.setItem('cai-session-user', 'user-van-hanh');
  });
  const response = page.waitForResponse((item) => item.url().endsWith('/api/health'));
  await page.goto('/');
  expect((await response).status()).toBe(200);
  // Trạng thái health nằm ở topbar của workspace; neo theo role/aria, không theo nhãn hiển thị.
  await expect(page.getByRole('status')).toContainText('API sẵn sàng');
  expect(errors).toEqual([]);
});
```

- [ ] **Step 3: Tạo `tests/e2e/login.spec.ts`**

```ts
import { expect, test } from '@playwright/test';

/** Mật khẩu bất kỳ đủ 6 ký tự; SPEC 008 không đối chiếu mật khẩu. */
const MAT_KHAU = 'abcdef';

test('gác trước workspace, giữ phiên qua reload và đăng xuất được', async ({ page }) => {
  await page.goto('/');

  // Context sạch nên chưa có phiên: dừng ở màn đăng nhập, workspace chưa mount.
  await expect(page.getByLabel('Tên đăng nhập')).toBeVisible();
  await expect(page.getByRole('status')).toHaveCount(0);

  await page.getByLabel('Tên đăng nhập').fill('user-van-hanh');
  await page.getByLabel('Mật khẩu').fill(MAT_KHAU);
  await page.getByRole('button', { name: 'Đăng nhập', exact: true }).click();

  await expect(page.getByRole('status')).toContainText('API sẵn sàng');

  await page.reload();
  await expect(page.getByRole('status')).toContainText('API sẵn sàng');

  await page.getByRole('button', { name: 'Đăng xuất' }).click();
  await expect(page.getByLabel('Tên đăng nhập')).toBeVisible();
});

test('từ chối tên đăng nhập không thuộc danh tính demo', async ({ page }) => {
  await page.goto('/');

  await page.getByLabel('Tên đăng nhập').fill('khong-ton-tai');
  await page.getByLabel('Mật khẩu').fill(MAT_KHAU);
  await page.getByRole('button', { name: 'Đăng nhập', exact: true }).click();

  await expect(page.getByRole('alert')).toContainText('Tên đăng nhập hoặc mật khẩu không đúng');
  await expect(page.getByRole('status')).toHaveCount(0);
});
```

Lưu ý về selector: nút Google có accessible name 'Đăng nhập với Google', mà Playwright khớp `name` theo substring nên **bắt buộc** dùng `{ exact: true }` cho nút 'Đăng nhập'.

- [ ] **Step 4: Chạy E2E**

```bash
npm run test:e2e
```

Expected: PASS, 3 test (1 trong `scaffold.spec.ts`, 2 trong `login.spec.ts`).

- [ ] **Step 5: Commit**

```bash
git add tests/e2e/scaffold.spec.ts tests/e2e/login.spec.ts
git commit -m "test(e2e): sửa scaffold spec theo gate đăng nhập và thêm spec đăng nhập

scaffold.spec.ts seed phiên demo qua addInitScript trước khi mở trang; giữ
nguyên assertion và mục đích kiểm FE nối BE thật.

login.spec.ts kiểm gate trước workspace, giữ phiên qua reload, đăng xuất và
từ chối tên đăng nhập không thuộc danh tính demo.

Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>"
```

---

### Task 7: Kiểm chứng toàn bộ và mở PR

**Files:**
- Không sửa mã nguồn. Chỉ chạy lệnh và viết PR.

**Interfaces:**
- Consumes: toàn bộ Task 1–6.
- Produces: PR vào `dev_fe`.

- [ ] **Step 1: Chạy đủ bốn check mà CI chạy**

[.github/workflows/ci.yml](../../../.github/workflows/ci.yml) chạy `npm run build`, `npm test`, `npm run test:api`, `npm run test:e2e`. Chạy cả bốn, kể cả `test:api` — thay đổi của task này là FE thuần nên nó phải pass y như trước; chạy để chứng minh không có regression, không phải để bỏ qua.

```bash
npm run build
```

Expected: PASS (`tsc --noEmit` rồi `vite build`).

```bash
npm test
```

Expected: PASS toàn bộ test Vitest.

```bash
npm run test:api
```

Expected: PASS, không đổi so với trước task này. Cần `uv sync --directory backend --locked` nếu chưa cài.

```bash
npm run test:e2e
```

Expected: PASS 3 test.

**Không ghi kết quả của lệnh nào vào PR nếu chưa thực sự chạy nó.** AGENTS.md cấm khẳng định đã chạy check khi chưa chạy.

- [ ] **Step 2: Xác nhận không thêm dependency**

```bash
git diff dev_fe --stat -- package.json package-lock.json apps/web/package.json
```

Expected: không có dòng nào (hai file không đổi).

- [ ] **Step 3: Xác nhận chỉ chạm allowed paths**

Branch này đã có sẵn 3 file tài liệu từ trước khi viết code (spec, index spec, plan này). Chúng nằm trong bảng thứ hai của spec §"Phạm vi file/module", nên phép kiểm phải so với **cả hai** bảng, không chỉ bảng implementation:

```bash
git diff dev_fe --name-only | grep -vxF \
  -e 'apps/web/src/App.tsx' \
  -e 'apps/web/src/App.test.tsx' \
  -e 'apps/web/src/auth/session.ts' \
  -e 'apps/web/src/auth/session.test.ts' \
  -e 'apps/web/src/components/auth/LoginView.tsx' \
  -e 'apps/web/src/components/auth/LoginView.test.tsx' \
  -e 'apps/web/src/components/workspace/Sidebar.tsx' \
  -e 'apps/web/src/i18n/locales/vi.ts' \
  -e 'apps/web/src/i18n/locales/en.ts' \
  -e 'apps/web/src/styles.css' \
  -e 'tests/e2e/scaffold.spec.ts' \
  -e 'tests/e2e/login.spec.ts' \
  -e 'docs/specs/008-man-dang-nhap-demo.md' \
  -e 'docs/specs/README.md' \
  -e 'docs/superpowers/plans/2026-09-21-man-dang-nhap-demo.md'
```

Expected: **không in ra gì** (exit code 1). Bất kỳ dòng nào in ra là file nằm ngoài phạm vi đã duyệt.

Chạy bằng Bash tool, không phải PowerShell.

- [ ] **Step 4: Kiểm bằng tay các acceptance còn lại**

Chạy `npm run dev` ở một terminal và `npm run dev:api` ở terminal khác, rồi kiểm và chụp màn hình:

- AC7: đăng nhập bằng `user-nhan-luc`, xác nhận workspace hiển thị theo quyền của danh tính này.
- AC13: đổi persona bằng dropdown Sidebar, reload, xác nhận giữ đúng persona vừa chọn.
- AC15: bật theme tối, xem màn đăng nhập đọc được, không có vùng chữ trùng màu nền.
- AC17: đang ở theme tối, bấm Đăng xuất — màn đăng nhập vẫn tối, không nhấp nháy sang sáng.
- AC18: từ trạng thái AC17, đăng nhập lại rồi bấm nút đổi theme **một lần** — giao diện phải chuyển sang sáng ngay, không phải bấm hai lần.

- [ ] **Step 5: Đẩy branch và mở PR vào `dev_fe`**

```bash
git push -u origin feat/man-dang-nhap
```

Mở PR với base là **`dev_fe`** (không phải `main`), theo `.github/pull_request_template.md`. Nội dung phải nêu:

- **Task/spec:** SPEC 008; F24/T05 còn pending nên đây là UI mô phỏng, **không phải** triển khai F24.
- **Thay đổi hành vi:** ứng dụng giờ mở ra màn đăng nhập thay vì vào thẳng workspace.
- **Phần ngoài phạm vi:** SSO thật, OAuth Google thật, endpoint auth backend, role matrix, `user-khong-quyen`, i18n-hóa `MockDataBadge`, lưu theme vào localStorage.
- **Module bị ảnh hưởng:** không đổi contract; backend không bị ảnh hưởng, mọi request vẫn gửi `X-Dev-User`.
- **Kiểm chứng:** dán kết quả thật của `npm run build`, `npm test`, `npm run test:e2e`; kèm ảnh chụp cho AC7, 13, 15, 17, 18.
- **Phần chưa kiểm chứng:** ghi rõ bất kỳ mục nào chưa chạy.
- **Ghi chú cho reviewer, nêu chủ động:**
  1. PR nhắm `dev_fe` theo yêu cầu trong trao đổi nhóm, trong khi CONTRIBUTING quy định PR vào `main` với 2 approval — cần Project Lead xác nhận.
  2. Có chạm 4 file dùng chung: `App.tsx`, `App.test.tsx`, `Sidebar.tsx`, `tests/e2e/scaffold.spec.ts`.
  3. Có sửa một lỗi có sẵn (state theme lệch DOM khi remount) vì gate đăng nhập làm nó lộ thêm.
- **Quyết định mới cần Project Lead duyệt:** SPEC 008 đang ở trạng thái Draft.

- [ ] **Step 6: Cập nhật trạng thái spec sau khi mở PR**

Điền số PR vào dòng `- Issue/PR:` trong `docs/specs/008-man-dang-nhap-demo.md`, rồi:

```bash
git add docs/specs/008-man-dang-nhap-demo.md
git commit -m "docs(spec): liên kết PR vào SPEC 008

Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>"
git push
```

---

## Đối chiếu acceptance criteria với task

| AC | Task | Cách kiểm |
| --- | --- | --- |
| 1 | 4 | `App.test.tsx` — "hiện màn đăng nhập khi chưa có phiên"; `login.spec.ts` |
| 2 | 3 | `LoginView.test.tsx` — "hiển thị đủ thành phần" |
| 3 | 3 | `LoginView.test.tsx` — "báo lỗi khi tên đăng nhập để trống" |
| 4 | 3 | `LoginView.test.tsx` — "báo lỗi khi mật khẩu ngắn hơn 6 ký tự" |
| 5 | 3, 6 | `LoginView.test.tsx` — "tên đăng nhập không thuộc danh tính demo"; `login.spec.ts` test 2 |
| 6 | 4 | `App.test.tsx` — "đăng nhập xong thì vào workspace và ghi phiên" |
| 7 | 7 | Kiểm bằng tay, có ảnh chụp |
| 8 | 3 | `LoginView.test.tsx` — "nút Google … không gọi mạng" |
| 9 | 3 | `LoginView.test.tsx` — "nút hiện mật khẩu đổi type" |
| 10 | 6 | `login.spec.ts` — reload sau khi đăng nhập |
| 11 | 5, 6 | `App.test.tsx` — "đăng xuất đưa về màn đăng nhập"; `login.spec.ts` |
| 12 | 4 | `App.test.tsx` — "coi phiên có giá trị lạ như chưa đăng nhập" |
| 13 | 4, 7 | `handleSelectUser` ghi phiên; kiểm bằng tay |
| 14 | 2 | `npm run typecheck` — `interface Translations` ràng buộc `en`, `satisfies` ràng buộc `vi` |
| 15 | 3, 7 | Kiểm bằng tay ở theme tối, có ảnh chụp |
| 16 | 3 | Hai lệnh `grep` ở Task 3 Step 6 |
| 17 | 4, 7 | `handleLogout` không đụng `data-theme`; kiểm bằng tay |
| 18 | 4, 7 | Khởi tạo theme từ DOM; kiểm bằng tay |
| 19 | 6 | `npm run test:e2e` |

## Rủi ro đã biết khi thực thi

- **Task 4 và Task 5 ghép đôi.** Task 4 thêm prop `onLogout` vào `WorkspaceApp` nhưng cố ý chưa truyền xuống `Sidebar`; Task 5 mới thêm prop vào `SidebarProps` và nối dây. Nếu review chặn Task 5, phải revert cả Task 4 hoặc bỏ prop thừa — đừng để `onLogout` treo lơ lửng trong repo.
- **E2E cần cổng 8000/5173 trống.** Nếu đang chạy `npm run dev` hoặc `npm run dev:api` thì phải tắt trước; `playwright.config.ts` đặt `reuseExistingServer: false`.
- **`setup.ts` không dọn `localStorage`** giữa các test và không nằm trong allowed paths. Vì vậy mỗi test file tự `window.localStorage.clear()` trong `beforeEach`. Nếu bỏ qua, test sẽ rò trạng thái sang nhau.
- **Accessible name 'Đăng nhập' trùng tiền tố với 'Đăng nhập với Google'.** Trong RTL, `getByRole('button', { name: 'Đăng nhập' })` khớp chính xác nên an toàn; trong Playwright thì khớp substring nên **bắt buộc** `{ exact: true }`.
