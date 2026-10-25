import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { KeyRound, Trash2 } from 'lucide';
import {
  asApiError, deleteComputerSavedLogin, endComputerSession, listComputerSavedLogins, listComputerSessions, resetComputer,
  type SavedLoginView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { useDirectory } from '../../api/useDirectory';
import { formatDateTime } from '../../lib/locale';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion } from '../common/Loading';
import { Modal } from '../common/Modal';
import { MorphIcon } from '../common/MorphIcon';
import { toastApiError, toastSuccess } from '../common/Toaster';
import { sectionClass, sectionHeadingClass } from '../workspace/AgentFormParts';
import { useRefDisplay } from '../workspace/identityDisplay';
import { hostOf, pageLabel } from '../workspace/computer/computerLabels';
import { ComputerDevices } from './ComputerDevices';

/**
 * Cài đặt › Máy tính của agent (Spec 171 §4, PC-1, PC-3, PC-8, PC-11): máy tính của bạn mà agent dùng được (Spec 173), máy
 * đang chạy của bạn (kết thúc), mật khẩu đã lưu theo agent và site (xoá), đặt lại máy của một agent (xoá cookie và đăng
 * nhập của các trang, tuỳ chọn cả mật khẩu đã lưu). Chỉ dữ liệu của chính người dùng; admin quản lý cả org ở mục "Máy tính
 * của agent" nhóm Tổ chức.
 */
export function ComputerSettings({ devUser }: { devUser: string }) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const directory = useDirectory();
  const logins = useApiResource((signal) => listComputerSavedLogins({ devUser, signal }), [devUser], undefined,
    `computer:saved-logins:${devUser}`);
  const sessions = useApiResource((signal) => listComputerSessions({ devUser, signal }), [devUser], 10000,
    `computer:sessions:${devUser}`);
  const [deleting, setDeleting] = useState<SavedLoginView | null>(null);
  const [busy, setBusy] = useState(false);
  const [agent, setAgent] = useState('');
  const [withLogins, setWithLogins] = useState(false);
  const [confirmReset, setConfirmReset] = useState(false);

  const agentIds = [...new Set([...directory.agents.map((item) => item.agent_id),
    ...(logins.data?.items ?? []).map((item) => item.agent_id),
    ...(sessions.data?.items ?? []).map((item) => item.agent_id)])];

  const remove = async (login: SavedLoginView) => {
    setBusy(true);
    try {
      await deleteComputerSavedLogin(login.login_id, { devUser });
      setDeleting(null);
      logins.reload();
      toastSuccess(t('settings.computer.logins.deleted', { site: hostOf(login.origin) }));
    } catch (cause) {
      toastApiError(asApiError(cause));
    } finally {
      setBusy(false);
    }
  };
  const end = async (sessionId: string) => {
    setBusy(true);
    try {
      await endComputerSession(sessionId, { devUser });
      sessions.reload();
    } catch (cause) {
      toastApiError(asApiError(cause));
    } finally {
      setBusy(false);
    }
  };
  const reset = async () => {
    setBusy(true);
    try {
      const receipt = await resetComputer(agent, { logins: withLogins }, { devUser });
      setConfirmReset(false);
      sessions.reload();
      logins.reload();
      toastSuccess(t('computer.fix.reset.done', { agent: refDisplay(agent).label, count: receipt.logins }));
    } catch (cause) {
      toastApiError(asApiError(cause));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="max-w-3xl space-y-8">
      <ComputerDevices devUser={devUser} onRevoked={sessions.reload} />
      <section className={sectionClass} aria-label={t('settings.computer.sessions.title')}>
        <h3 className={sectionHeadingClass}>{t('settings.computer.sessions.title')}</h3>
        <p className="text-xs text-[var(--muted-foreground)]">{t('settings.computer.sessions.intro')}</p>
        {sessions.error && <ApiErrorBanner error={sessions.error} onRetry={sessions.reload} />}
        {sessions.loading && !sessions.data && <LoadingRegion loading label={t('settings.loading')} />}
        {sessions.data && sessions.data.items.length === 0 && (
          <p className="text-xs text-[var(--muted-foreground)]">{t('settings.computer.sessions.empty')}</p>
        )}
        {(sessions.data?.items ?? []).length > 0 && (
          <ul className="divide-y divide-[var(--border)] rounded-lg border border-[var(--border)]">
            {(sessions.data?.items ?? []).map((session) => (
              <li key={session.session_id} className="flex flex-wrap items-center gap-2 px-3 py-2.5 text-sm">
                <span className="min-w-0 flex-1">
                  <span className="block font-medium">{refDisplay(session.agent_id).label}</span>
                  <span className="block truncate text-xs text-[var(--muted-foreground)]">
                    {t(`computer.status.${session.status === 'ready' ? 'live' : session.status === 'starting' ? 'starting' : 'ended'}`)}
                    {pageLabel(session.url, session.title) ? ` · ${pageLabel(session.url, session.title)}` : ''}
                  </span>
                </span>
                <button type="button" className="btn ghost text-xs" disabled={busy} onClick={() => void end(session.session_id)}>
                  {t('computer.panel.end')}
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className={sectionClass} aria-label={t('settings.computer.logins.title')}>
        <h3 className={sectionHeadingClass}>{t('settings.computer.logins.title')}</h3>
        <p className="text-xs text-[var(--muted-foreground)]">{t('settings.computer.logins.intro')}</p>
        {logins.error && <ApiErrorBanner error={logins.error} onRetry={logins.reload} />}
        {logins.loading && !logins.data && <LoadingRegion loading label={t('settings.loading')} />}
        {logins.data && logins.data.items.length === 0 && (
          <p className="text-xs text-[var(--muted-foreground)]">{t('settings.computer.logins.empty')}</p>
        )}
        {(logins.data?.items ?? []).length > 0 && (
          <div className="overflow-x-auto rounded-lg border border-[var(--border)]">
            <table className="w-full text-sm" data-testid="saved-logins">
              <thead className="bg-[var(--secondary)] text-xs text-[var(--muted-foreground)]">
                <tr>
                  <th scope="col" className="px-3 py-2 text-left font-medium">{t('settings.computer.logins.site')}</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium">{t('settings.computer.logins.account')}</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium">{t('settings.computer.logins.agent')}</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium">{t('settings.computer.logins.lastUsed')}</th>
                  <th scope="col" className="w-10 px-3 py-2"><span className="sr-only">{t('settings.computer.logins.delete')}</span></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border)]">
                {(logins.data?.items ?? []).map((login) => (
                  <tr key={login.login_id}>
                    <td className="px-3 py-2.5 mono">
                      <span className="flex items-center gap-1.5">
                        <MorphIcon icon={KeyRound} size={12} className="flex-none text-[var(--muted-foreground)]" />
                        {hostOf(login.origin)}
                      </span>
                    </td>
                    <td className="px-3 py-2.5">{login.username_hint}</td>
                    <td className="px-3 py-2.5">{refDisplay(login.agent_id).label}</td>
                    <td className="px-3 py-2.5 text-xs text-[var(--muted-foreground)]">
                      {login.last_used_at ? formatDateTime(login.last_used_at) : t('settings.computer.logins.never')}
                    </td>
                    <td className="px-3 py-2.5 text-right">
                      <button type="button" className="icon-button" onClick={() => setDeleting(login)}
                        aria-label={t('settings.computer.logins.deleteOne', { site: hostOf(login.origin), account: login.username_hint })}>
                        <MorphIcon icon={Trash2} size={14} />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className={sectionClass} aria-label={t('settings.computer.reset.title')}>
        <h3 className={sectionHeadingClass}>{t('settings.computer.reset.title')}</h3>
        <p className="text-xs text-[var(--muted-foreground)]">{t('settings.computer.reset.intro')}</p>
        <div className="flex flex-wrap items-end gap-3">
          <label className="text-xs font-medium">
            <span className="mb-1 block">{t('settings.computer.reset.agent')}</span>
            <select className="control min-w-48" value={agent} onChange={(event) => setAgent(event.target.value)}
              data-testid="computer-reset-agent">
              <option value="">{t('common.selectPlaceholder')}</option>
              {agentIds.map((id) => <option key={id} value={id}>{refDisplay(id).label}</option>)}
            </select>
          </label>
          <label className="flex items-center gap-2 pb-2 text-xs">
            <input type="checkbox" className="h-4 w-4 accent-[var(--selected)]" checked={withLogins}
              onChange={(event) => setWithLogins(event.target.checked)} />
            {t('computer.fix.reset.withLogins')}
          </label>
          <button type="button" className="btn danger text-xs" disabled={!agent || busy} onClick={() => setConfirmReset(true)}>
            {t('computer.fix.reset.label')}
          </button>
        </div>
      </section>

      <Modal isOpen={deleting !== null} onClose={() => setDeleting(null)} size="sm" title={t('settings.computer.logins.deleteTitle')}
        footer={(
          <>
            <button type="button" className="btn ghost text-xs" onClick={() => setDeleting(null)}>{t('computer.cancel')}</button>
            <button type="button" className="btn danger text-xs" disabled={busy} onClick={() => deleting && void remove(deleting)}
              data-testid="saved-login-delete-confirm">
              {t('settings.computer.logins.delete')}
            </button>
          </>
        )}>
        {deleting && (
          <p className="text-sm">{t('settings.computer.logins.deleteBody', {
            account: deleting.username_hint, site: hostOf(deleting.origin), agent: refDisplay(deleting.agent_id).label })}</p>
        )}
      </Modal>
      <Modal isOpen={confirmReset} onClose={() => setConfirmReset(false)} size="sm"
        title={t('computer.fix.reset.confirmTitle', { agent: refDisplay(agent).label })}
        footer={(
          <>
            <button type="button" className="btn ghost text-xs" onClick={() => setConfirmReset(false)}>{t('computer.cancel')}</button>
            <button type="button" className="btn danger text-xs" disabled={busy} onClick={() => void reset()}
              data-testid="computer-reset-confirm">
              {t('computer.fix.reset.label')}
            </button>
          </>
        )}>
        <p className="text-sm">{t(withLogins ? 'settings.computer.reset.bodyWithLogins' : 'computer.fix.reset.confirmBody',
          { agent: refDisplay(agent).label })}</p>
      </Modal>
    </div>
  );
}
