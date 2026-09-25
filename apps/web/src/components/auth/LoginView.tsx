import React, { useId, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Eye, EyeOff } from 'lucide';
import { MorphIcon } from '../common/MorphIcon';
import { DEV_PERSONAS, isKnownPersona } from '../../api/identities';
import type { PersonaId } from '../../types/cai-workspace';

/**
 * Màn đăng nhập mô phỏng cho local/test/demo (Spec 011 §3).
 *
 * Không phải xác thực: mật khẩu chỉ được kiểm độ dài, tên đăng nhập đối chiếu với người mẫu của
 * people file local (`api/identities.ts`). Component này **không gọi mạng**. Thay bằng SSO thật.
 */

const MIN_PASSWORD_LENGTH = 6;

type ErrorField = 'username' | 'password';

interface LoginViewProps {
  onSuccess: (principalId: PersonaId) => void;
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
  const orgs = [...new Set(Object.values(DEV_PERSONAS).map(persona => persona.org))];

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
            placeholder={t('auth.usernamePlaceholder', 'user-sample-manager')}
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
            {orgs.map(org => (
              <optgroup key={org} label={org}>
                {Object.values(DEV_PERSONAS).filter(persona => persona.org === org).map(persona => (
                  <option key={persona.id} value={persona.id}>
                    {persona.full} — {persona.id}
                  </option>
                ))}
              </optgroup>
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
              'Màn này chỉ phục vụ môi trường local/test/demo: danh tính là người mẫu trong people file, mật khẩu không được đối chiếu. Đăng nhập doanh nghiệp chưa triển khai.'
            )}
          </span>
        </div>
      </div>
    </div>
  );
};
