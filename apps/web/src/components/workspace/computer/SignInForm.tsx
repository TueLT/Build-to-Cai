import React, { useCallback, useEffect, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { KeyRound, Lock, RefreshCw } from 'lucide';
import {
  asApiError, readComputerSignInFields, signInWithSavedLogin, submitComputerSignIn,
  type ApiError, type SavedLoginView, type SignInFieldView, type SignInFieldsView,
} from '../../../api/client';
import { ApiErrorBanner } from '../../common/ApiStateBanner';
import { InlineAlert } from '../../common/InlineAlert';
import { LoadingRegion } from '../../common/Loading';
import { MorphIcon } from '../../common/MorphIcon';
import { toastApiError } from '../../common/Toaster';
import { hostOf } from './computerLabels';

const AUTOCOMPLETE: Record<SignInFieldView['kind'], string> = {
  username: 'off', password: 'new-password', code: 'one-time-code', other: 'off',
};

/**
 * Form đăng nhập riêng (Spec 171 §3–4, PC-3, PC-4, CV-11): ô lấy từ trang đang mở (chỉ nhãn và loại), người điền, server
 * gõ thẳng vào trang — giá trị không vào hội thoại, không tới model, không hiện lại (ô xoá ngay sau khi gửi). **Lưu bảo
 * mật** mã hoá tài khoản + mật khẩu cho agent này và site này; mật khẩu đã lưu chỉ điền sau khi người xác nhận.
 * Đăng nhập nhiều bước (tài khoản → mật khẩu → mã): **Đọc lại ô** sau mỗi bước.
 */
export function SignInForm({ sessionId, devUser, site }: { sessionId: string; devUser: string; site: string }) {
  const { t } = useTranslation();
  const formId = useId();
  const [view, setView] = useState<SignInFieldsView | null>(null);
  const [loadError, setLoadError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const [values, setValues] = useState<Record<string, string>>({});
  const [save, setSave] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ tone: 'success' | 'warning'; text: string } | null>(null);
  const [confirmLogin, setConfirmLogin] = useState<SavedLoginView | null>(null);

  const read = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setLoadError(null);
    try {
      const next = await readComputerSignInFields(sessionId, { devUser, signal });
      setView(next);
      setValues({});
      setSave(false);
    } catch (cause) {
      if (signal?.aborted) return;
      setLoadError(asApiError(cause));
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, [sessionId, devUser]);

  useEffect(() => {
    const controller = new AbortController();
    void read(controller.signal);
    return () => controller.abort();
  }, [read]);

  const fields = view?.fields ?? [];
  const filled = Object.fromEntries(Object.entries(values).filter(([, value]) => value.length > 0));
  const canSave = fields.some((field) => field.kind === 'password' && filled[field.field_id])
    && fields.some((field) => field.kind === 'username' && filled[field.field_id]);

  const send = async (submit: boolean) => {
    if (!view || Object.keys(filled).length === 0) return;
    setBusy(true);
    setNotice(null);
    try {
      const receipt = await submitComputerSignIn(sessionId,
        { origin: view.origin, values: filled, submit, save: save && canSave }, { devUser });
      setNotice({ tone: 'success', text: t(receipt.submitted ? 'computer.signIn.sent' : 'computer.signIn.filled',
        { count: receipt.filled }) + (receipt.saved_login ? ` ${t('computer.signIn.savedNote')}` : '') });
      setValues({});
      setSave(false);
    } catch (cause) {
      const error = asApiError(cause);
      if (error.code === 'page_changed') {
        setNotice({ tone: 'warning', text: t('computer.signIn.pageChanged') });
        void read();
      } else {
        toastApiError(error);
      }
    } finally {
      setBusy(false);
    }
  };

  const applySaved = async (login: SavedLoginView) => {
    setBusy(true);
    setNotice(null);
    try {
      const receipt = await signInWithSavedLogin(sessionId, { login_id: login.login_id, submit: true }, { devUser });
      setConfirmLogin(null);
      setNotice({ tone: 'success', text: t(receipt.submitted ? 'computer.signIn.sent' : 'computer.signIn.filled',
        { count: receipt.filled }) });
    } catch (cause) {
      toastApiError(asApiError(cause));
    } finally {
      setBusy(false);
    }
  };

  const onSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    void send(true);
  };

  if (loading && !view) return <LoadingRegion loading label={t('computer.signIn.reading')} />;
  const origin = view ? hostOf(view.origin) : site;

  return (
    <section aria-label={t('computer.signIn.region', { site: origin })} className="space-y-3" data-testid="computer-sign-in">
      <p className="flex items-start gap-2 text-xs text-[var(--muted-foreground)]">
        <MorphIcon icon={Lock} size={14} className="mt-0.5 flex-none text-[var(--green)]" />
        <span>{t('computer.signIn.privacy')}</span>
      </p>
      {loadError && <ApiErrorBanner error={loadError} onRetry={() => void read()} />}

      {(view?.saved_logins ?? []).length > 0 && (
        <div className="space-y-1.5">
          <p className="text-xs font-semibold text-[var(--muted-foreground)]">{t('computer.signIn.savedTitle', { site: origin })}</p>
          {(view?.saved_logins ?? []).map((login) => (
            <div key={login.login_id} className="rounded-[var(--radius-md)] border border-[var(--border)] p-2.5 text-xs">
              {confirmLogin?.login_id === login.login_id ? (
                <div className="space-y-2" role="group" aria-label={t('computer.signIn.confirmSaved', { account: login.username_hint, site: origin })}>
                  <p>{t('computer.signIn.confirmSaved', { account: login.username_hint, site: origin })}</p>
                  <div className="flex flex-wrap gap-2">
                    <button type="button" className="btn primary text-xs" disabled={busy} onClick={() => void applySaved(login)}
                      data-testid="computer-saved-login-confirm">
                      {t('computer.signIn.confirmSavedYes')}
                    </button>
                    <button type="button" className="btn ghost text-xs" onClick={() => setConfirmLogin(null)}>{t('computer.cancel')}</button>
                  </div>
                </div>
              ) : (
                <button type="button" className="flex w-full items-center gap-2 text-left" disabled={busy}
                  onClick={() => setConfirmLogin(login)} data-testid="computer-saved-login">
                  <MorphIcon icon={KeyRound} size={14} className="flex-none text-[var(--muted-foreground)]" />
                  <span className="min-w-0 flex-1">{t('computer.signIn.useSaved', { account: login.username_hint })}</span>
                </button>
              )}
            </div>
          ))}
        </div>
      )}

      {view && fields.length === 0 ? (
        <InlineAlert severity="info" action={(
          <button type="button" className="btn ghost !h-7 text-xs" onClick={() => void read()} disabled={loading}>
            <MorphIcon icon={RefreshCw} size={12} /> {t('computer.signIn.reread')}
          </button>
        )}>{t('computer.signIn.noFields')}</InlineAlert>
      ) : view ? (
        <form id={formId} onSubmit={onSubmit} className="space-y-2.5" autoComplete="off">
          {fields.map((field) => {
            const inputId = `${formId}-${field.field_id}`;
            const label = field.label || t(`computer.signIn.kind.${field.kind}`);
            return (
              <div key={field.field_id}>
                <label htmlFor={inputId} className="mb-1 block text-xs font-medium">{label}</label>
                <input id={inputId} className="control w-full" value={values[field.field_id] ?? ''}
                  type={field.kind === 'password' ? 'password' : 'text'} maxLength={512}
                  autoComplete={AUTOCOMPLETE[field.kind]} spellCheck={false} autoCapitalize="off"
                  inputMode={field.kind === 'code' ? 'numeric' : undefined} data-field-kind={field.kind}
                  onChange={(event) => setValues((current) => ({ ...current, [field.field_id]: event.target.value }))} />
              </div>
            );
          })}
          <label className={`flex items-start gap-2 text-xs ${canSave ? '' : 'text-[var(--muted-foreground)]'}`}>
            <input type="checkbox" className="mt-0.5 h-4 w-4 accent-[var(--selected)]" checked={save && canSave}
              disabled={!canSave} onChange={(event) => setSave(event.target.checked)} data-testid="computer-save-login" />
            <span>
              <span className="font-medium">{t('computer.signIn.save')}</span>
              <span className="block text-[var(--muted-foreground)]">{t('computer.signIn.saveHint', { site: origin })}</span>
            </span>
          </label>
          <div className="flex flex-wrap gap-2">
            <button type="submit" className="btn primary text-xs" disabled={busy || Object.keys(filled).length === 0}
              data-testid="computer-sign-in-submit">
              {t('computer.signIn.submit')}
            </button>
            <button type="button" className="btn ghost text-xs" disabled={busy || Object.keys(filled).length === 0}
              onClick={() => void send(false)}>
              {t('computer.signIn.fillOnly')}
            </button>
            <button type="button" className="btn ghost text-xs" disabled={busy || loading} onClick={() => void read()}>
              <MorphIcon icon={RefreshCw} size={12} /> {t('computer.signIn.reread')}
            </button>
          </div>
        </form>
      ) : null}
      {notice && <InlineAlert severity={notice.tone} live="status">{notice.text}</InlineAlert>}
    </section>
  );
}
