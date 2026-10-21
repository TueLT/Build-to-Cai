import React, { useEffect, useId, useState } from 'react';
import { Navigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { CaiWorkspaceLogo } from '../common/CaiWorkspaceLogo';
import {
  asApiError, createSignupOrg, describeApiError, getSignup, type SignupTemplate, type SignupView as SignupInfo,
} from '../../api/client';

/**
 * Màn tạo tổ chức (Spec 098 §2): tài khoản Google vừa đăng nhập chưa thuộc tổ chức nào (callback đặt cookie `cai_signup`
 * rồi chuyển tới `/signup`).
 *
 * - Không có cookie hợp lệ (401) → về `/login?error=signup_expired`; tự đăng ký tắt (404) → `google_not_linked` như cũ.
 * - Form chỉ tạo tổ chức MỚI (tên tổ chức, tên của bạn); người gửi là quản trị viên. Thành công: server đặt cookie phiên,
 *   trình duyệt đi tới `next` (màn đồng ý kết nối Google như lần đăng nhập đầu, hoặc Tổng quan).
 * - Hết suất trong ngày (biết qua `GET` hoặc 429 lúc gửi): form khóa, báo thử lại ngày mai; 429 `signup_rate_limited`
 *   (mạng này đã tạo đủ org hôm nay, Spec 112 §7) báo đúng lý do đó.
 * - Chọn Template khởi đầu (Spec 162 §3) khi danh mục có từ hai mục `signup` trở lên; mục đầu là mặc định. Một mục thì
 *   không hiện lựa chọn (vẫn gửi mục đó). Mục vừa bị gỡ khỏi danh mục (422 `template_not_available`) → tải lại
 *   danh sách và báo chọn lại.
 */

const MAX_NAME = 80;

const localized = (text: SignupTemplate['title'], language: string | undefined) =>
  (language?.startsWith('en') ? text.en : text.vi);

type Exit = 'signup_expired' | 'google_not_linked';

export const SignupView: React.FC = () => {
  const { t, i18n } = useTranslation();
  const orgNameId = useId();
  const templateName = useId();
  const displayNameId = useId();
  const [info, setInfo] = useState<SignupInfo | null>(null);
  const [exit, setExit] = useState<Exit | null>(null);
  const [orgName, setOrgName] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [template, setTemplate] = useState<string | null>(null);
  const [full, setFull] = useState(false);
  // Spec 112 §7: hết suất của mạng (IP rút gọn) này, không phải của cả cAI.
  const [fullNetwork, setFullNetwork] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = (signal?: AbortSignal, keepName = false) => getSignup(signal)
    .then((value) => {
      setInfo(value);
      if (!keepName) setDisplayName(value.display_name);
      setFull(!value.available);
      setTemplate((current) => (value.templates.some((item) => item.entry_id === current)
        ? current : value.templates[0]?.entry_id ?? null));
    })
    .catch((cause) => {
      if (signal?.aborted) return;
      const failure = asApiError(cause);
      setExit(failure.status === 404 ? 'google_not_linked' : 'signup_expired');
    });

  // Tải một lần khi mở màn.
  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, []);

  if (exit) return <Navigate to={`/login?error=${exit}`} replace />;

  const choices = info?.templates ?? [];

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const org = orgName.trim();
    const name = displayName.trim();
    if (!org || !name) {
      setError(t(!org ? 'auth.signup.orgNameRequired' : 'auth.signup.displayNameRequired'));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const created = await createSignupOrg({
        org_name: org, display_name: name, ...(template ? { template } : {}),
      });
      window.location.assign(created.next);
    } catch (cause) {
      const failure = asApiError(cause);
      setBusy(false);
      if (failure.status === 401) setExit('signup_expired');
      else if (failure.status === 404) setExit('google_not_linked');
      else if (failure.code === 'signup_limit_reached') setFull(true);
      else if (failure.code === 'signup_rate_limited') {
        setFull(true);
        setFullNetwork(true);
      }
      else if (failure.code === 'google_email_taken') setError(t('auth.signup.taken'));
      else if (failure.code === 'template_not_available') {
        setError(t('auth.signup.templateUnavailable'));
        void load(undefined, true);
      }
      else setError(describeApiError(failure));
    }
  };

  return (
    <div className="login-shell">
      <div className="login-card">
        <div className="mb-6 flex flex-col items-start gap-4 text-[var(--foreground)]">
          <CaiWorkspaceLogo height={40} className="-ml-1" />
          <h1 className="text-[length:var(--text-lg)] font-semibold leading-tight">{t('auth.signup.title')}</h1>
        </div>

        {info && (<>
          <p className="mb-2 text-[length:var(--text-sm)] text-[var(--foreground)]">{t('auth.signup.intro')}</p>
          <p data-testid="signup-account" className="mb-5 text-[length:var(--text-sm)] text-[var(--muted-foreground)]">
            {t('auth.signup.account', { email: info.email })}
          </p>

          {full && (
            <p role="status" data-testid="signup-full"
              className="mb-4 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--muted)] p-2.5 text-[length:var(--text-sm)] text-[var(--foreground)]">
              {t(fullNetwork ? 'auth.signup.fullNetwork' : 'auth.signup.full')}
            </p>
          )}

          <form onSubmit={(event) => { void handleSubmit(event); }} noValidate aria-label={t('auth.signup.title')}>
            <fieldset disabled={full || busy} className="contents">
              <label htmlFor={orgNameId} className="block mb-1.5 text-[length:var(--text-sm)] font-medium text-[var(--foreground)]">
                {t('auth.signup.orgName')}
              </label>
              <input id={orgNameId} type="text" autoComplete="organization" maxLength={MAX_NAME}
                placeholder={t('auth.signup.orgNamePlaceholder')} value={orgName}
                onChange={(event) => setOrgName(event.target.value)} className="control w-full" autoFocus />

              <label htmlFor={displayNameId} className="block mt-4 mb-1.5 text-[length:var(--text-sm)] font-medium text-[var(--foreground)]">
                {t('auth.signup.displayName')}
              </label>
              <input id={displayNameId} type="text" autoComplete="name" maxLength={MAX_NAME} value={displayName}
                onChange={(event) => setDisplayName(event.target.value)} className="control w-full" />

              {choices.length > 1 && (
                <div role="radiogroup" aria-labelledby={`${templateName}-legend`} data-testid="signup-templates"
                  className="mt-4">
                  <p id={`${templateName}-legend`}
                    className="mb-1 text-[length:var(--text-sm)] font-medium text-[var(--foreground)]">
                    {t('auth.signup.template')}
                  </p>
                  <p className="mb-2 text-[length:var(--text-xs)] text-[var(--muted-foreground)]">
                    {t('auth.signup.templateHint')}
                  </p>
                  <div className="grid gap-2">
                    {choices.map((item) => {
                      const selected = template === item.entry_id;
                      return (
                        <label key={item.entry_id} className={`flex cursor-pointer items-start gap-2 rounded-[var(--radius-md)] border p-2.5 text-[length:var(--text-sm)] transition-colors ${
                          selected ? 'border-[var(--selected)] bg-[var(--muted)]' : 'border-[var(--border)] hover:border-[var(--muted-foreground)]'}`}>
                          <input type="radio" name={templateName} value={item.entry_id} checked={selected}
                            onChange={() => setTemplate(item.entry_id)} className="mt-0.5" />
                          <span className="min-w-0">
                            <span className="block font-medium text-[var(--foreground)]">
                              {localized(item.title, i18n.language)}
                            </span>
                            <span className="block text-[var(--muted-foreground)]">
                              {localized(item.summary, i18n.language)}
                            </span>
                            <span className="mt-1 block text-[length:var(--text-xs)] text-[var(--muted-foreground)]">
                              {t('auth.signup.templateCounts', { agents: item.agents, skills: item.skills })}
                            </span>
                          </span>
                        </label>
                      );
                    })}
                  </div>
                </div>
              )}

              {error && <p role="alert" className="mt-2 text-[length:var(--text-sm)] text-[var(--red)]">{error}</p>}

              <button type="submit" className="btn primary block mt-5 disabled:opacity-50 disabled:cursor-not-allowed">
                {busy ? t('auth.signup.submitting') : t('auth.signup.submit')}
              </button>
            </fieldset>
          </form>

          <a href="/login" className="mt-4 block text-[length:var(--text-sm)] text-[var(--muted-foreground)] underline">
            {t('auth.signup.otherAccount')}
          </a>
        </>)}
      </div>
    </div>
  );
};
