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
  const demoAccountId = useId();
  const usernameRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [demoAccount, setDemoAccount] = useState<PersonaId | ''>('');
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

        <form onSubmit={handleSubmit} noValidate>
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
            placeholder={t('auth.usernamePlaceholder', 'user-van-hanh')}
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

        <div className="flex items-center gap-2 my-4 text-[length:var(--text-xs)] text-[var(--muted-foreground)]">
          <span className="flex-1 h-px bg-[var(--border)]" />
          <span>{t('auth.or', 'hoặc')}</span>
          <span className="flex-1 h-px bg-[var(--border)]" />
        </div>

        <button type="button" className="btn block" onClick={() => onSuccess(DEFAULT_DEV_USER)}>
          <GoogleMark />
          {t('auth.google', 'Đăng nhập với Google')}
        </button>

        <div className="mt-5 pt-4 border-t border-[var(--border)]">
          <label htmlFor={demoAccountId} className="block mb-2 text-[length:var(--text-sm)] font-medium text-[var(--foreground)]">
            {t('auth.demoAccount', 'Chọn tài khoản demo để test')}
          </label>
          <select
            id={demoAccountId}
            value={demoAccount}
            onChange={event => setDemoAccount(event.target.value as PersonaId | '')}
            className="w-full h-[38px] px-2.5 rounded-[var(--radius-md)] bg-[var(--background)] text-[var(--foreground)] border border-[var(--input)] focus:outline-none focus:ring-1 focus:ring-[var(--ring)]"
          >
            <option value="">{t('auth.demoPlaceholder', 'Chọn một tài khoản…')}</option>
            {Object.values(DEV_PERSONAS).map(persona => (
              <option key={persona.id} value={persona.id}>
                {t(`auth.demoNames.${persona.id}`)} — {persona.id}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="btn block mt-2 disabled:opacity-50 disabled:cursor-not-allowed"
            disabled={!demoAccount}
            onClick={() => { if (demoAccount) onSuccess(demoAccount); }}
          >
            {t('auth.demoEnter', 'Vào bằng tài khoản demo')}
          </button>
        </div>

        <div
          role="note"
          className="mt-6 p-2.5 rounded-lg border border-[var(--amber)] bg-[var(--amber-soft)] text-[11px] leading-relaxed text-[var(--foreground)]"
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
