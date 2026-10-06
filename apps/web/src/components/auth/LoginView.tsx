import React, { useEffect, useId, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Eye, EyeOff } from 'lucide';
import { MorphIcon } from '../common/MorphIcon';
import { Dropdown } from '../common/Dropdown';
import { DEV_PERSONAS, isKnownPersona } from '../../api/identities';
import { getAuthConfig, googleSignInUrl, type AuthConfigView } from '../../api/client';
import type { PersonaId } from '../../types/cai-workspace';

/**
 * Màn đăng nhập (Spec 057 §7, Spec 011 §3).
 *
 * - **Đăng nhập bằng Google** (khi `GET /auth/config` báo `google_enabled`): liên kết thường tới
 *   `/api/v1/auth/google/start?next=` — server lo PKCE/state, quay về với cookie phiên; lỗi quay về `/login?error=`.
 * - **Người mẫu** (chỉ khi `dev_identity_enabled`, tức local/test/demo): không phải xác thực — mật khẩu chỉ được kiểm
 *   độ dài, tên đăng nhập đối chiếu với người mẫu của people file local (`api/identities.ts`).
 *
 * Không đọc được config (backend cũ chưa có route, lỗi mạng): giữ luồng người mẫu như trước, ẩn nút Google.
 */

const MIN_PASSWORD_LENGTH = 6;
const CONFIG_FALLBACK: AuthConfigView = { google_enabled: false, dev_identity_enabled: true };

type ErrorField = 'username' | 'password';

interface LoginViewProps {
  onSuccess: (principalId: PersonaId) => void;
  /** Đích sau đăng nhập Google (đường dẫn nội bộ đã lọc ở App). */
  next?: string;
}

/** Logo "G" 4 màu chính thức của Google (inline, không tải ngoài). */
function GoogleLogo() {
  return (
    <svg viewBox="0 0 48 48" aria-hidden="true" focusable="false">
      <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
      <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
      <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
      <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
      <path fill="none" d="M0 0h48v48H0z" />
    </svg>
  );
}

/** Lỗi đăng nhập Google mà server gắn khi đưa trình duyệt về `/login?error=…`. */
function readSignInError(): string | null {
  if (typeof window === 'undefined') return null;
  return new URLSearchParams(window.location.search).get('error');
}

export const LoginView: React.FC<LoginViewProps> = ({ onSuccess, next = '/workspace' }) => {
  const { t } = useTranslation();
  const [config, setConfig] = useState<AuthConfigView | null>(null);
  const [signInError] = useState(readSignInError);
  useEffect(() => {
    const controller = new AbortController();
    getAuthConfig(controller.signal)
      .then((value) => setConfig({
        google_enabled: Boolean(value.google_enabled), dev_identity_enabled: Boolean(value.dev_identity_enabled),
      }))
      .catch(() => { if (!controller.signal.aborted) setConfig(CONFIG_FALLBACK); });
    return () => controller.abort();
  }, []);
  const usernameId = useId();
  const passwordId = useId();
  const demoAccountId = useId();
  const usernameRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [demoAccount, setDemoAccount] = useState<PersonaId | ''>('');
  const [error, setError] = useState<{ field: ErrorField; message: string } | null>(null);
  // Giữ thứ tự nhóm theo org; org hiện ở dòng phụ vì Dropdown không có nhóm.
  const orgs = [...new Set(Object.values(DEV_PERSONAS).map(persona => persona.org))];
  const demoOptions = orgs.flatMap(org => Object.values(DEV_PERSONAS)
    .filter(persona => persona.org === org)
    .map(persona => ({
      value: persona.id,
      label: persona.full,
      sublabel: `${persona.org} · ${persona.id}`,
      icon: (
        <span className="flex h-6 w-6 flex-none items-center justify-center rounded-full bg-[var(--blue-soft)] text-[10px] font-semibold text-[var(--blue)]">
          {persona.initials}
        </span>
      ),
    })));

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
    if (!isKnownPersona(name)) {
      fail('username', t('auth.errorInvalidCredentials', 'Tên đăng nhập hoặc mật khẩu không đúng'));
      return;
    }

    setError(null);
    onSuccess(name);
  };

  const inputClass = (field: ErrorField) =>
    `w-full h-[38px] px-2.5 rounded-[var(--radius-md)] bg-[var(--background)] text-[var(--foreground)] border ${
      error?.field === field ? 'border-[var(--red)]' : 'border-[var(--input)]'
    } text-[length:var(--text-base)] placeholder:text-[var(--muted-foreground)] focus:outline-none focus:ring-1 focus:ring-[var(--ring)] transition-colors`;

  return (
    <div className="login-shell">
      <div className="login-card">
        <div className="flex items-center gap-2.5 mb-6">
          <img
            src="/logo-dark.svg"
            alt=""
            className="w-9 h-9 flex-none rounded-lg bg-[var(--brand-chip)] p-1.5"
          />
          <div className="min-w-0">
            <div className="text-[length:var(--text-lg)] font-semibold leading-tight text-[var(--foreground)]">
              {t('auth.title', 'Đăng nhập')}
            </div>
            <div className="text-[length:var(--text-sm)] text-[var(--muted-foreground)] leading-tight">
              {t('auth.subtitle', 'cAI Workspace')}
            </div>
          </div>
        </div>

        {signInError && (
          <p role="alert" data-testid="signin-error"
            className="mb-4 rounded-[var(--radius-md)] border border-[var(--red)]/40 bg-[var(--red-soft)] p-2.5 text-[length:var(--text-sm)] text-[var(--red)]">
            {signInError === 'google_not_linked' ? t('auth.googleNotLinked') : t('auth.googleFailed')}
          </p>
        )}

        {config?.google_enabled && (
          <a className="google-signin" href={googleSignInUrl(next)}>
            <GoogleLogo />
            <span>{t('auth.google')}</span>
          </a>
        )}

        {config && !config.google_enabled && !config.dev_identity_enabled && (
          <p role="status" className="text-[length:var(--text-sm)] text-[var(--muted-foreground)]">{t('auth.noMethod')}</p>
        )}

        {config?.google_enabled && config.dev_identity_enabled && (
          <div className="my-5 flex items-center gap-3 text-[length:var(--text-sm)] text-[var(--muted-foreground)]">
            <span className="h-px flex-1 bg-[var(--border)]" />
            <span>{t('auth.orSample')}</span>
            <span className="h-px flex-1 bg-[var(--border)]" />
          </div>
        )}

        {config?.dev_identity_enabled && (<>
        <form onSubmit={handleSubmit} noValidate aria-label={t('auth.title', 'Đăng nhập')}>
          <label
            htmlFor={usernameId}
            className="block mb-1.5 text-[length:var(--text-sm)] font-medium text-[var(--foreground)]"
          >
            {t('auth.username', 'Tên đăng nhập')}
          </label>
          <input
            id={usernameId}
            ref={usernameRef}
            type="text"
            autoComplete="username"
            placeholder={t('auth.usernamePlaceholder', 'Nhập tên đăng nhập')}
            value={username}
            onChange={(event) => setUsername(event.target.value)}
            aria-invalid={error?.field === 'username' ? true : undefined}
            className={inputClass('username')}
          />

          <label
            htmlFor={passwordId}
            className="block mt-4 mb-1.5 text-[length:var(--text-sm)] font-medium text-[var(--foreground)]"
          >
            {t('auth.password', 'Mật khẩu')}
          </label>
          <div className="relative">
            <input
              id={passwordId}
              ref={passwordRef}
              type={showPassword ? 'text' : 'password'}
              autoComplete="current-password"
              placeholder={t('auth.passwordPlaceholder', 'Nhập mật khẩu')}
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
              className="icon-button password-toggle"
            >
              <MorphIcon icon={showPassword ? EyeOff : Eye} size={15} />
            </button>
          </div>

          {error && (
            <p
              role="alert"
              className="mt-2 text-[length:var(--text-sm)] text-[var(--red)]"
            >
              {error.message}
            </p>
          )}

          <button type="submit" className="btn primary block mt-5">
            {t('auth.submit', 'Đăng nhập')}
          </button>
        </form>

        <div className="mt-5 pt-4 border-t border-[var(--border)]">
          <label htmlFor={demoAccountId} className="block mb-2 text-[length:var(--text-sm)] font-medium text-[var(--foreground)]">
            {t('auth.demoAccount', 'Chọn tài khoản demo để test')}
          </label>
          <Dropdown<PersonaId>
            id={demoAccountId}
            aria-label={t('auth.demoAccount', 'Chọn tài khoản demo để test')}
            width="full"
            size="lg"
            placement="top"
            showCheckmark
            options={demoOptions}
            value={demoAccount || undefined}
            onChange={setDemoAccount}
            placeholder={t('auth.demoPlaceholder', 'Chọn một tài khoản…')}
          />
          <button
            type="button"
            className="btn block mt-2 disabled:opacity-50 disabled:cursor-not-allowed"
            disabled={!demoAccount}
            onClick={() => { if (demoAccount) onSuccess(demoAccount); }}
          >
            {t('auth.demoEnter', 'Vào bằng tài khoản demo')}
          </button>
        </div>
        </>)}
      </div>
    </div>
  );
};
