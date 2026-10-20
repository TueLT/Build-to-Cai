import React, { useEffect, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Dropdown } from '../common/Dropdown';
import { GoogleLogo } from '../common/GoogleLogo';
import { CaiWorkspaceLogo } from '../common/CaiWorkspaceLogo';
import {
  DEV_PERSONAS, ONBOARDING_PEOPLE, initialsOf, isSystemPrincipal, registerPersonas, shortOrgLabel,
} from '../../api/identities';
import { getAuthConfig, getDevPersonas, googleSignInUrl, type AuthConfigView, type DevPersonaOrg } from '../../api/client';
import type { PersonaId } from '../../types/cai-workspace';

/**
 * Màn đăng nhập (Spec 057 §7, Spec 011 §3).
 *
 * - **Đăng nhập bằng Google** (khi `GET /auth/config` báo `google_enabled`): liên kết thường tới
 *   `/api/v1/auth/google/start?next=` — server lo PKCE/state, quay về với cookie phiên; lỗi quay về `/login?error=`.
 * - **Người mẫu** (chỉ khi `dev_identity_enabled`, tức local/test/demo): không phải xác thực, chọn một người trong danh
 *   sách rồi vào; không có ô tên đăng nhập/mật khẩu (20/10/2026). Danh sách lấy từ DB (`GET /auth/dev-personas`): người của mỗi org gốc, mỗi org một nhóm có dòng tiêu đề nhỏ
 *   (tên ngắn của Template/org, vd "GSM"), dòng phụ là role. Backend chưa có route → dùng danh sách chép tay (`api/identities.ts`).
 *
 * Không đọc được config (backend cũ chưa có route, lỗi mạng): giữ luồng người mẫu như trước, ẩn nút Google.
 * `?error=signup_expired`: màn tạo tổ chức (Spec 098) mất cookie `cai_signup` (hết 30 phút), đăng nhập Google lại.
 */

const CONFIG_FALLBACK: AuthConfigView = { google_enabled: false, dev_identity_enabled: true };

interface LoginViewProps {
  onSuccess: (principalId: PersonaId) => void;
  /** Đích sau đăng nhập Google (đường dẫn nội bộ đã lọc ở App). */
  next?: string;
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
  const demoAccountId = useId();

  const [demoAccount, setDemoAccount] = useState<PersonaId | ''>('');
  // Người mẫu từ DB; null = chưa tải hoặc backend chưa có route (dùng danh sách chép tay).
  const [dbPersonas, setDbPersonas] = useState<DevPersonaOrg[] | null>(null);
  useEffect(() => {
    if (!config?.dev_identity_enabled) return undefined;
    const controller = new AbortController();
    getDevPersonas(controller.signal)
      .then((page) => {
        registerPersonas(page.items.flatMap((org) => org.people.map((person) => (
          { id: person.principal_id, name: person.display_name, org: org.org_id }))));
        setDbPersonas(page.items);
      })
      .catch(() => { /* backend cũ hoặc lỗi mạng: giữ danh sách chép tay */ });
    return () => controller.abort();
  }, [config?.dev_identity_enabled]);

  const avatar = (initials: string) => (
    <span className="flex h-6 w-6 flex-none items-center justify-center rounded-full bg-[var(--info-soft)] text-xs font-semibold text-[var(--info)]">
      {initials}
    </span>
  );
  const demoOptions = dbPersonas
    ? dbPersonas.flatMap((org) => {
      // Dòng tiêu đề nhỏ của nhóm: tên ngắn của Template/org (vd "GSM").
      const group = shortOrgLabel(org.template_name ?? org.org_name);
      const listed = new Set(org.people.map((person) => person.principal_id));
      // Người chờ onboard (chưa là principal) vẫn chọn được để demo luồng onboard.
      const pending = ONBOARDING_PEOPLE.filter((person) => person.org === org.org_id && !listed.has(person.id));
      return [
        ...org.people.filter((person) => !isSystemPrincipal(person.principal_id)).map((person) => {
          const roles = person.roles.join(', ');
          return {
            value: person.principal_id,
            label: person.display_name,
            // Role trùng tên tài khoản thì không lặp lại.
            sublabel: !roles ? t('auth.noRole', 'Chưa có role') : roles === person.display_name ? undefined : roles,
            icon: avatar(initialsOf(person.display_name)),
            group,
          };
        }),
        ...pending.map((person) => ({
          value: person.id,
          label: person.name,
          sublabel: t('auth.pendingOnboard', 'Chờ onboard, chưa có role'),
          icon: avatar(initialsOf(person.name)),
          group,
        })),
      ];
    })
    // Dự phòng: nhóm theo org của danh sách chép tay.
    : [...new Set(Object.values(DEV_PERSONAS).map(persona => persona.org))].flatMap(org => Object.values(DEV_PERSONAS)
      .filter(persona => persona.org === org && !isSystemPrincipal(persona.id))
      .map(persona => ({ value: persona.id, label: persona.full, icon: avatar(persona.initials) })));

  return (
    <div className="login-shell">
      <div className="login-card">
        {/* Logo cAI Workspace (lockup) thay cho chip logo + dòng tên; chữ theo màu chữ của theme. */}
        <div className="mb-6 flex flex-col items-start gap-4 text-[var(--foreground)]">
          <CaiWorkspaceLogo height={40} className="-ml-1" />
          <h1 className="text-[length:var(--text-lg)] font-semibold leading-tight">{t('auth.title', 'Đăng nhập')}</h1>
        </div>

        {signInError && (
          <p role="alert" data-testid="signin-error"
            className="mb-4 rounded-[var(--radius-md)] border border-[var(--red)]/40 bg-[var(--red-soft)] p-2.5 text-[length:var(--text-sm)] text-[var(--red)]">
            {signInError === 'google_not_linked' ? t('auth.googleNotLinked')
              : signInError === 'signup_expired' ? t('auth.signupExpired') : t('auth.googleFailed')}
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

        {config?.dev_identity_enabled && (
        <div>
          <label htmlFor={demoAccountId} className="block mb-2 text-[length:var(--text-sm)] font-medium text-[var(--foreground)]">
            {t('auth.demoAccount', 'Chọn tài khoản demo để test')}
          </label>
          <Dropdown<PersonaId>
            id={demoAccountId}
            aria-label={t('auth.demoAccount', 'Chọn tài khoản demo để test')}
            width="full"
            size="lg"
            showCheckmark
            menuTextSize="sm"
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
        )}
      </div>
    </div>
  );
};
