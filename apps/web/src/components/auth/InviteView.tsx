import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { CaiWorkspaceLogo } from '../common/CaiWorkspaceLogo';
import {
  acceptInvite, asApiError, describeApiError, googleSignInUrl, previewInvite, type InvitePreview,
} from '../../api/client';
import { formatDateTime } from '../../lib/locale';

/**
 * Trang nhận lời mời vào tổ chức (Spec 114, AD-2). Link có dạng `/invite#<token>`: token nằm sau `#` nên trình duyệt không
 * gửi nó lên server (không vào log, không vào `Referer`). Trang cất token vào sessionStorage của tab rồi bỏ `#` khỏi
 * thanh địa chỉ, để còn token sau vòng đăng nhập Google (Google đưa trình duyệt về `/invite`).
 *
 * - Chưa đăng nhập Google: hiện tổ chức, người mời, role, space, email được mời (đã che) và nút "Tiếp tục với Google".
 * - Đã đăng nhập (callback đặt cookie `cai_signup` cho tài khoản chưa thuộc tổ chức nào): nút "Nhận lời mời". Lời mời qua
 *   email mà tài khoản khác email → báo, cho chọn tài khoản khác.
 * - `?account=member`: tài khoản Google vừa chọn đã thuộc một tổ chức (email Google là duy nhất trên cAI) nên không nhận
 *   được lời mời; đã đăng nhập vào tổ chức của mình.
 * - Lời mời đã dùng, đã thu hồi hoặc hết hạn: báo nhờ quản trị viên gửi lời mời mới.
 */

const TOKEN_KEY = 'cai.invite.token';
const START_URL = googleSignInUrl('/invite');

function readToken(): string | null {
  const fromHash = window.location.hash.replace(/^#/, '').trim();
  try {
    if (fromHash) {
      window.sessionStorage.setItem(TOKEN_KEY, fromHash);
      window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}`);
      return fromHash;
    }
    return window.sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return fromHash || null;
  }
}

function forgetToken(): void {
  try {
    window.sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    // Trình duyệt chặn sessionStorage: không có gì để xóa.
  }
}

type Problem = 'invalid' | 'mismatch' | 'taken' | 'outdated' | null;

export const InviteView: React.FC = () => {
  const { t } = useTranslation();
  const [token] = useState(readToken);
  const member = new URLSearchParams(window.location.search).get('account') === 'member';
  const [preview, setPreview] = useState<InvitePreview | null>(null);
  const [problem, setProblem] = useState<Problem>(token ? null : 'invalid');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Tải nội dung lời mời một lần khi mở trang.
  useEffect(() => {
    if (!token) return undefined;
    const controller = new AbortController();
    previewInvite(token, controller.signal)
      .then((value) => {
        setPreview(value);
        if (value.email_matches === false) setProblem('mismatch');
      })
      .catch((cause) => {
        if (controller.signal.aborted) return;
        const failure = asApiError(cause);
        if (failure.code === 'invite_invalid' || failure.status === 422) {
          forgetToken();
          setProblem('invalid');
        } else setError(describeApiError(failure));
      });
    return () => controller.abort();
  }, [token]);

  const handleAccept = async () => {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      const accepted = await acceptInvite(token);
      forgetToken();
      window.location.assign(accepted.next);
    } catch (cause) {
      const failure = asApiError(cause);
      setBusy(false);
      if (failure.code === 'invite_invalid') {
        forgetToken();
        setProblem('invalid');
      } else if (failure.code === 'invite_email_mismatch') setProblem('mismatch');
      else if (failure.code === 'google_email_taken') setProblem('taken');
      else if (failure.code === 'invite_outdated') setProblem('outdated');
      else if (failure.status === 401) setPreview((current) => current && { ...current, google_email: null, email_matches: null });
      else setError(describeApiError(failure));
    }
  };

  const otherAccount = (
    <a href={START_URL} className="mt-4 block text-[length:var(--text-sm)] text-[var(--muted-foreground)] underline">
      {t('auth.invite.otherAccount')}
    </a>
  );

  let body: React.ReactNode = null;
  if (problem === 'invalid') {
    body = (
      <>
        <p role="alert" data-testid="invite-invalid" className="text-[length:var(--text-sm)] text-[var(--foreground)]">
          {t('auth.invite.invalid')}
        </p>
        <a href="/login" className="btn mt-5">{t('auth.invite.toLogin')}</a>
      </>
    );
  } else if (member) {
    body = (
      <>
        <p role="alert" data-testid="invite-member" className="text-[length:var(--text-sm)] text-[var(--foreground)]">
          {t('auth.invite.alreadyMember')}
        </p>
        <a href="/" className="btn primary mt-5">{t('auth.invite.openCai')}</a>
        {otherAccount}
      </>
    );
  } else if (preview) {
    const roles = [...preview.roles, ...preview.space_roles].join(', ');
    body = (
      <>
        <p className="mb-2 text-[length:var(--text-sm)] text-[var(--foreground)]" data-testid="invite-summary">
          {preview.space_name
            ? t('auth.invite.summarySpace', { inviter: preview.inviter_name, org: preview.org_name, space: preview.space_name })
            : t('auth.invite.summary', { inviter: preview.inviter_name, org: preview.org_name })}
        </p>
        {roles && (
          <p className="mb-2 text-[length:var(--text-sm)] text-[var(--muted-foreground)]">{t('auth.invite.roles', { roles })}</p>
        )}
        {preview.email_hint && (
          <p className="mb-2 text-[length:var(--text-sm)] text-[var(--muted-foreground)]">
            {t('auth.invite.forEmail', { email: preview.email_hint })}
          </p>
        )}
        <p className="mb-5 text-[length:var(--text-xs)] text-[var(--muted-foreground)]">
          {t('auth.invite.expires', { when: formatDateTime(preview.expires_at) })}
        </p>

        {preview.google_email === null ? (
          <a href={START_URL} className="btn primary">{t('auth.invite.continueGoogle')}</a>
        ) : (
          <>
            <p data-testid="invite-account" className="mb-4 text-[length:var(--text-sm)] text-[var(--foreground)]">
              {t('auth.invite.account', { email: preview.google_email })}
            </p>
            {problem === null && (
              <button type="button" className="btn primary disabled:opacity-50" disabled={busy}
                onClick={() => { void handleAccept(); }}>
                {busy ? t('auth.invite.accepting') : t('auth.invite.accept')}
              </button>
            )}
            {problem && (
              <p role="alert" className="text-[length:var(--text-sm)] text-[var(--red)]">
                {problem === 'mismatch' ? t('auth.invite.mismatch', { email: preview.email_hint ?? '' })
                  : problem === 'taken' ? t('auth.invite.taken') : t('auth.invite.outdated')}
              </p>
            )}
            {otherAccount}
          </>
        )}
      </>
    );
  }

  return (
    <div className="login-shell">
      <div className="login-card">
        <div className="mb-6 flex flex-col items-start gap-4 text-[var(--foreground)]">
          <CaiWorkspaceLogo height={40} className="-ml-1" />
          <h1 className="text-[length:var(--text-lg)] font-semibold leading-tight">
            {preview && !member && problem !== 'invalid' ? t('auth.invite.titleOrg', { org: preview.org_name }) : t('auth.invite.title')}
          </h1>
        </div>
        {body}
        {error && <p role="alert" className="mt-3 text-[length:var(--text-sm)] text-[var(--red)]">{error}</p>}
      </div>
    </div>
  );
};
