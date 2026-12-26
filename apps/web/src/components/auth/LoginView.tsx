import React, { useEffect, useId, useRef, useState } from 'react';
import { ArrowRight, CircleAlert } from 'lucide';
import { useTranslation } from 'react-i18next';
import { CaiWorkspaceLogo } from '../common/CaiWorkspaceLogo';
import { Dropdown, type DropdownOption } from '../common/Dropdown';
import { GoogleLogo } from '../common/GoogleLogo';
import { MorphIcon } from '../common/MorphIcon';
import {
  DEV_PERSONAS, initialsOf, isSystemPrincipal, registerPersonas, shortOrgLabel,
} from '../../api/identities';
import { getAuthConfig, getDevPersonas, googleSignInUrl, type AuthConfigView, type DevPersonaOrg } from '../../api/client';
import type { PersonaId } from '../../types/cai-workspace';
import './LoginView.css';

/**
 * Màn đăng nhập (Spec 057 §7, Spec 011 §3).
 *
 * - **Đăng nhập bằng Google** (khi `GET /auth/config` báo `google_enabled`): liên kết thường tới
 *   `/api/v1/auth/google/start?next=` — server lo PKCE/state, quay về với cookie phiên; lỗi quay về `/login?error=`.
 * - **Người mẫu** (chỉ khi `dev_identity_enabled`, tức local/test/demo): không phải xác thực, chọn một người trong danh
 *   sách rồi vào; không có ô tên đăng nhập/mật khẩu (20/10/2026). Danh sách lấy từ DB (`GET /auth/dev-personas`): người của mỗi org gốc, mỗi org một nhóm có dòng tiêu đề nhỏ
 *   (tên ngắn của Template/org), dòng phụ là role. Backend chưa có route → dùng danh sách chép tay (`api/identities.ts`).
 *
 * Không đọc được config (backend cũ chưa có route, lỗi mạng): giữ luồng người mẫu như trước, ẩn nút Google.
 * `?error=signup_expired`: màn tạo tổ chức (Spec 098) mất cookie `cai_signup` (hết 30 phút), đăng nhập Google lại.
 */

const CONFIG_FALLBACK: AuthConfigView = { google_enabled: false, dev_identity_enabled: true };

interface LoginViewProps {
  onSuccess: (principalId: PersonaId) => void;
  /** Đích sau đăng nhập Google (đường dẫn nội bộ đã lọc ở App). */
  next?: string;
  demoAccessCode?: string;
}

interface BlossomBurst {
  id: number;
  x: number;
  y: number;
}

/** Lỗi đăng nhập Google mà server gắn khi đưa trình duyệt về `/login?error=…`. */
function readSignInError(): string | null {
  if (typeof window === 'undefined') return null;
  return new URLSearchParams(window.location.search).get('error');
}

function readDemoInvite(): string | null {
  if (typeof window === 'undefined') return null;
  return new URLSearchParams(window.location.hash.slice(1)).get('demo');
}

async function loadLoginConfig(demoInvite: string | null, signal: AbortSignal): Promise<AuthConfigView> {
  if (demoInvite) {
    // Đổi mã của link lấy cookie trước khi yêu cầu danh sách người mẫu.
    const response = await fetch('/api/preview-access', {
      method: 'POST', headers: { Accept: 'application/json' }, body: new URLSearchParams({ code: demoInvite }), signal,
    });
    if (response.status === 204 && !signal.aborted && readDemoInvite() === demoInvite) {
      const { pathname, search } = window.location;
      window.history.replaceState(window.history.state, '', `${pathname}${search}`);
    }
  }
  return getAuthConfig(signal);
}

/** Cánh hoa trang trí: chuyển động bằng CSS, không bắt chuột hay đi vào accessibility tree. */
function SakuraBackground() {
  return (
    <div className="login-sakura" aria-hidden="true">
      {Array.from({ length: 30 }, (_, index) => (
        <span key={index} className="login-sakura-petal" style={{
          '--petal-left': `${(index * 47 + 7) % 103}%`,
          '--petal-size': `${18 + (index * 7) % 19}px`,
          '--petal-duration': `${17 + (index * 3) % 15}s`,
          '--petal-delay': `${-((index * 7.3) % 32)}s`,
          '--petal-drift': `${(index % 2 ? -1 : 1) * (35 + (index * 17) % 100)}px`,
          '--petal-turn': `${index * 37}deg`,
          '--petal-sway': `${3 + index % 4}s`,
        } as React.CSSProperties}>
          <svg className="login-sakura-petal-shape" viewBox="0 0 32 38" focusable="false">
            <path d="M16 36C12 29 2 22 2 12C2 5 7 1 12 2L16 7L20 2C25 1 30 5 30 12C30 22 20 30 16 36Z" fill="currentColor" />
            <path d="M16 31C18 22 19 15 17 10" fill="none" stroke="white" strokeOpacity=".3" strokeLinecap="round" />
          </svg>
        </span>
      ))}
    </div>
  );
}

export const LoginView: React.FC<LoginViewProps> = ({ onSuccess, next = '/workspace', demoAccessCode }) => {
  const { t } = useTranslation();
  const [blossomBursts, setBlossomBursts] = useState<BlossomBurst[]>([]);
  const nextBurstId = useRef(0);
  useEffect(() => {
    const motion = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    if (!motion) return undefined;
    const clearBursts = () => { if (motion.matches) setBlossomBursts([]); };
    motion.addEventListener('change', clearBursts);
    return () => motion.removeEventListener('change', clearBursts);
  }, []);
  const moveGlow = (event: React.PointerEvent<HTMLElement>) => {
    if (event.pointerType === 'touch') return;
    const bounds = event.currentTarget.getBoundingClientRect();
    event.currentTarget.style.setProperty('--login-pointer-x', `${event.clientX - bounds.left}px`);
    event.currentTarget.style.setProperty('--login-pointer-y', `${event.clientY - bounds.top}px`);
  };
  const bloomAtPointer = (event: React.PointerEvent<HTMLElement>) => {
    if (event.button !== 0 || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
    const bounds = event.currentTarget.getBoundingClientRect();
    const burst = { id: nextBurstId.current++, x: event.clientX - bounds.left, y: event.clientY - bounds.top };
    setBlossomBursts((previous) => [...previous.slice(-5), burst]);
  };
  const [config, setConfig] = useState<AuthConfigView | null>(null);
  const [signInError] = useState(readSignInError);
  const [legacyInvite] = useState(readDemoInvite);
  const demoInvite = demoAccessCode ?? legacyInvite;
  useEffect(() => {
    const controller = new AbortController();
    loadLoginConfig(demoInvite, controller.signal)
      .then((value) => setConfig({
        google_enabled: Boolean(value.google_enabled), dev_identity_enabled: Boolean(value.dev_identity_enabled),
        preview_access_required: value.preview_access_required === true,
      }))
      .catch(() => {
        if (!controller.signal.aborted) {
          setConfig(demoInvite ? { ...CONFIG_FALLBACK, preview_access_required: true } : CONFIG_FALLBACK);
        }
      });
    return () => controller.abort();
  }, [demoInvite]);
  const demoAccountId = useId();
  const titleId = useId();

  const [demoAccount, setDemoAccount] = useState<PersonaId | ''>('');
  // Người mẫu từ DB; null = chưa tải hoặc backend chưa có route (dùng danh sách chép tay).
  const [dbPersonas, setDbPersonas] = useState<DevPersonaOrg[] | null>(null);
  useEffect(() => {
    if (!config?.dev_identity_enabled || config.preview_access_required) return undefined;
    const controller = new AbortController();
    getDevPersonas(controller.signal)
      .then((page) => {
        if (controller.signal.aborted) return;
        registerPersonas(page.items.flatMap((org) => org.people.map((person) => (
          { id: person.principal_id, name: person.display_name, org: org.org_id }))));
        setDbPersonas(page.items);
      })
      .catch(() => { /* backend cũ hoặc lỗi mạng: giữ danh sách chép tay */ });
    return () => controller.abort();
  }, [config?.dev_identity_enabled, config?.preview_access_required]);

  const avatar = (initials: string) => (
    <span className="flex h-6 w-6 flex-none items-center justify-center rounded-full bg-[var(--info-soft)] text-xs font-semibold text-[var(--info)]">
      {initials}
    </span>
  );
  const demoOptions: DropdownOption<PersonaId>[] = dbPersonas
    ? dbPersonas.flatMap((org) => {
      // Dòng tiêu đề nhỏ của nhóm: tên ngắn của Template/org.
      const group = shortOrgLabel(org.template_name ?? org.org_name);
      return org.people.filter((person) => !isSystemPrincipal(person.principal_id)).map((person) => {
        const roles = person.roles.join(', ');
        return {
          value: person.principal_id,
          label: person.display_name,
          // Role trùng tên tài khoản thì không lặp lại.
          sublabel: !roles ? t('auth.noRole', 'Chưa có role') : roles === person.display_name ? undefined : roles,
          icon: avatar(initialsOf(person.display_name)),
          group,
        };
      });
    })
    // Dự phòng: nhóm theo org của danh sách chép tay.
    : demoInvite ? [] : [...new Set(Object.values(DEV_PERSONAS).map(persona => persona.org))].flatMap(org => Object.values(DEV_PERSONAS)
      .filter(persona => persona.org === org && !isSystemPrincipal(persona.id))
      .map(persona => ({ value: persona.id, label: persona.full, icon: avatar(persona.initials) })));
  return (
    <main className="login-shell login-signin" onPointerMove={moveGlow} onPointerDown={bloomAtPointer}>
      <SakuraBackground />
      <div className="login-blossom-interactions" aria-hidden="true">
        {blossomBursts.map((burst) => (
          <span key={burst.id} className="login-blossom-burst" style={{ left: burst.x, top: burst.y }}
            onAnimationEnd={(event) => {
              if (event.target === event.currentTarget) {
                setBlossomBursts((previous) => previous.filter((item) => item.id !== burst.id));
              }
            }}>
            {Array.from({ length: 5 }, (_, index) => (
              <span key={index} className="login-blossom-spark" style={{ '--spark-angle': `${index * 72}deg` } as React.CSSProperties} />
            ))}
          </span>
        ))}
      </div>
      <div className="login-signin-layout">
        <aside className="login-signin-story">
          <CaiWorkspaceLogo height={38} className="login-signin-brand" />
          <div className="login-signin-art" aria-hidden="true">
            <div className="login-signin-orbit login-signin-orbit-outer" />
            <div className="login-signin-orbit login-signin-orbit-inner" />
            <div className="login-signin-art-core">
              <CaiWorkspaceLogo variant="mark" height={96} title={null} />
            </div>
            <span className="login-signin-orbit-dot login-signin-orbit-dot-one" />
            <span className="login-signin-orbit-dot login-signin-orbit-dot-two" />
          </div>
          <div className="login-signin-story-copy">
            <p className="login-signin-eyebrow">{t('auth.workspaceLabel')}</p>
            <h2 className="login-signin-story-title">
              <span>{t('auth.storyTitle')}</span>
              <span>{t('auth.storyTitleAccent')}</span>
            </h2>
            <p className="login-signin-story-description">{t('auth.storyDescription')}</p>
          </div>
        </aside>

      <section className="login-signin-card" aria-labelledby={titleId}>
        <CaiWorkspaceLogo height={36} className="login-signin-mobile-brand" />
        <header className="login-signin-header">
          <p className="login-signin-eyebrow">{t('auth.welcome')}</p>
          <h1 id={titleId} className="login-signin-title">{t('auth.title', 'Đăng nhập')}</h1>
          <p className="login-signin-intro">{t('auth.intro')}</p>
        </header>

        {config?.google_enabled && signInError && (
          <div role="alert" data-testid="signin-error" className="login-signin-error">
            <MorphIcon icon={CircleAlert} size={17} aria-hidden="true" />
            <p>{signInError === 'google_not_linked' ? t('auth.googleNotLinked')
              : signInError === 'signup_expired' ? t('auth.signupExpired')
              : signInError === 'rate_limited' ? t('auth.signinRateLimited') : t('auth.googleFailed')}</p>
          </div>
        )}

        {config?.preview_access_required && (
          <p role="status" className="login-signin-status">{t(demoInvite ? 'auth.demoLinkFailed' : 'auth.demoLinkRequired')}</p>
        )}

        {config?.google_enabled && !config.preview_access_required && (
          <a className="google-signin" href={googleSignInUrl(next)}>
            <GoogleLogo />
            <span>{t('auth.google')}</span>
          </a>
        )}

        {config && !config.preview_access_required && !config.google_enabled && !config.dev_identity_enabled && (
          <p role="status" className="login-signin-status">{t('auth.noMethod')}</p>
        )}

        {config?.google_enabled && config.dev_identity_enabled && !config.preview_access_required && (
          <div className="login-signin-divider">
            <span aria-hidden="true" />
            <span>{t('auth.orSample')}</span>
            <span aria-hidden="true" />
          </div>
        )}

        {config?.dev_identity_enabled && !config.preview_access_required && (
        <div className="login-signin-demo">
          <label htmlFor={demoAccountId} className="login-signin-label">
            {t('auth.demoAccount', 'Chọn tài khoản demo để test')}
          </label>
          <Dropdown<PersonaId>
            id={demoAccountId}
            aria-label={t('auth.demoAccount', 'Chọn tài khoản demo để test')}
            width="full"
            size="lg"
            showCheckmark
            menuTextSize="sm"
            placement="top"
            className="login-persona-picker"
            menuClassName="login-persona-menu"
            options={demoOptions}
            value={demoAccount || undefined}
            onChange={setDemoAccount}
            placeholder={t('auth.demoPlaceholder', 'Chọn một tài khoản…')}
          />
          <button
            type="button"
            className="login-signin-submit"
            disabled={!demoAccount}
            onClick={() => { if (demoAccount) onSuccess(demoAccount); }}
          >
            <span>{t('auth.demoEnter', 'Vào bằng tài khoản demo')}</span>
            <MorphIcon icon={ArrowRight} size={18} className="login-signin-arrow" aria-hidden="true" />
          </button>
        </div>
        )}
      </section>
      </div>
    </main>
  );
};
