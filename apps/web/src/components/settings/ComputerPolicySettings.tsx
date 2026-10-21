import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ShieldAlert } from 'lucide';
import {
  adminResetComputer, asApiError, endComputerSession, getComputerPolicy, listComputerSessions, saveComputerPolicy,
  type ApiError, type NetworkPolicyView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { useDirectory } from '../../api/useDirectory';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { InlineAlert } from '../common/InlineAlert';
import { LoadingRegion } from '../common/Loading';
import { Modal } from '../common/Modal';
import { MorphIcon } from '../common/MorphIcon';
import { SegmentedSwitch } from '../common/SegmentedSwitch';
import { toastApiError, toastSuccess } from '../common/Toaster';
import { sectionClass, sectionHeadingClass } from '../workspace/AgentFormParts';
import { useRefDisplay } from '../workspace/identityDisplay';
import { pageLabel } from '../workspace/computer/computerLabels';

type ListName = 'allow' | 'deny' | 'ask';
interface Draft { mode: NetworkPolicyView['mode']; allow: string; deny: string; ask: string }

const draftOf = (policy: NetworkPolicyView): Draft => ({
  mode: policy.mode, allow: policy.allow.join('\n'), deny: policy.deny.join('\n'), ask: policy.ask.join('\n'),
});
const patterns = (text: string) => [...new Set(text.split(/[\n,]/).map((item) => item.trim().toLowerCase()).filter(Boolean))];

/** Mục chỉ hiện khi `GET /computer/policy` trả 200 (admin org). */
export function useComputerPolicyAccess(devUser: string): boolean | null {
  const probe = useApiResource((signal) => getComputerPolicy({ devUser, signal }).then(() => true), [devUser]);
  if (probe.data === true) return true;
  return probe.loading ? null : false;
}

/**
 * Cài đặt › Tổ chức › Máy tính của agent (Spec 172 §4, AD-7, AD-10, PC-7): chính sách mạng của org — cho mọi site trừ danh
 * sách chặn, hoặc chỉ các site được phép; site cần duyệt mỗi lần agent dùng; danh sách chặn của hệ thống (không sửa ở
 * đây); mạng nội bộ luôn bị chặn. Ghi theo `version` (hai admin sửa cùng lúc → báo tải lại). Thêm: máy đang chạy của org
 * (kết thúc được, không xem được màn hình) và đặt lại máy/mật khẩu đã lưu của một agent cho một người hoặc cả org.
 */
export function ComputerPolicySettings({ devUser }: { devUser: string }) {
  const { t } = useTranslation();
  const policy = useApiResource((signal) => getComputerPolicy({ devUser, signal }), [devUser], undefined,
    `computer:policy:${devUser}`);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  useEffect(() => {
    if (policy.data) setDraft(draftOf(policy.data));
  }, [policy.data]);

  if (!policy.data || !draft) {
    return policy.error ? <ApiErrorBanner error={policy.error} onRetry={policy.reload} />
      : <LoadingRegion loading label={t('settings.loading')} />;
  }
  const current = policy.data;
  const dirty = JSON.stringify(draftOf(current)) !== JSON.stringify({ ...draft,
    allow: patterns(draft.allow).join('\n'), deny: patterns(draft.deny).join('\n'), ask: patterns(draft.ask).join('\n') });

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      await saveComputerPolicy({ mode: draft.mode, allow: patterns(draft.allow), deny: patterns(draft.deny),
        ask: patterns(draft.ask), expected_version: current.version }, { devUser });
      policy.reload();
      toastSuccess(t('settings.computerPolicy.saved'));
    } catch (cause) {
      setError(asApiError(cause));
    } finally {
      setSaving(false);
    }
  };
  const list = (name: ListName) => (
    <label className="block text-xs">
      <span className="mb-1 block font-medium">{t(`settings.computerPolicy.${name}.label`)}</span>
      <span className="mb-1.5 block text-[var(--muted-foreground)]">{t(`settings.computerPolicy.${name}.help`)}</span>
      <textarea className="control mono w-full" rows={4} value={draft[name]} spellCheck={false}
        placeholder={t('settings.computerPolicy.placeholder')} data-testid={`computer-policy-${name}`}
        onChange={(event) => setDraft({ ...draft, [name]: event.target.value })} />
    </label>
  );

  return (
    <div className="max-w-3xl space-y-8">
      <section className={sectionClass} aria-label={t('settings.computerPolicy.title')}>
        <h3 className={sectionHeadingClass}>{t('settings.computerPolicy.title')}</h3>
        <p className="text-xs text-[var(--muted-foreground)]">{t('settings.computerPolicy.intro')}</p>
        <SegmentedSwitch label={t('settings.computerPolicy.mode')} value={draft.mode}
          onChange={(mode) => setDraft({ ...draft, mode })}
          options={[
            { value: 'allow_all', label: t('settings.computerPolicy.modes.allow_all') },
            { value: 'allowlist', label: t('settings.computerPolicy.modes.allowlist') },
          ]} />
        <p className="text-xs text-[var(--muted-foreground)]">{t(`settings.computerPolicy.modeHelp.${draft.mode}`)}</p>
        {draft.mode === 'allowlist' && list('allow')}
        {list('deny')}
        {list('ask')}
        <InlineAlert severity="info">
          <span className="flex items-start gap-1.5">
            <MorphIcon icon={ShieldAlert} size={14} className="mt-0.5 flex-none" />
            <span>
              {t('settings.computerPolicy.always')}
              {current.deployment_deny.length > 0 && (
                <> {t('settings.computerPolicy.deployment', { list: current.deployment_deny.join(', ') })}</>
              )}
            </span>
          </span>
        </InlineAlert>
        {error && (error.code === 'version_conflict' ? (
          <InlineAlert severity="warning" live="alert" action={(
            <button type="button" className="btn ghost !h-7 text-xs" onClick={() => { setError(null); policy.reload(); }}>
              {t('settings.computerPolicy.reload')}
            </button>
          )}>{t('settings.computerPolicy.conflict')}</InlineAlert>
        ) : error.code === 'invalid_policy' ? (
          <InlineAlert severity="error" live="alert">{t('settings.computerPolicy.invalid', { detail: error.message })}</InlineAlert>
        ) : <ApiErrorBanner error={error} />)}
        <div className="flex gap-2">
          <button type="button" className="btn primary text-xs" disabled={!dirty || saving} onClick={() => void save()}
            data-testid="computer-policy-save">
            {saving ? t('settings.computerPolicy.saving') : t('settings.computerPolicy.save')}
          </button>
          <button type="button" className="btn ghost text-xs" disabled={!dirty || saving} onClick={() => setDraft(draftOf(current))}>
            {t('settings.computerPolicy.discard')}
          </button>
        </div>
      </section>
      <OrgComputers devUser={devUser} />
    </div>
  );
}

/** Máy đang chạy của org (admin kết thúc được) và đặt lại máy của một agent cho một người hoặc mọi người (AD-10). */
function OrgComputers({ devUser }: { devUser: string }) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const directory = useDirectory();
  const sessions = useApiResource((signal) => listComputerSessions({ devUser, signal, scope: 'org' }), [devUser], 10000,
    `computer:org-sessions:${devUser}`);
  const [agent, setAgent] = useState('');
  const [person, setPerson] = useState('');
  const [withLogins, setWithLogins] = useState(true);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const people = [...directory.members.values()].filter((member) => member.kind === 'user');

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
      const receipt = await adminResetComputer({ agent_id: agent, principal_id: person || null, logins: withLogins }, { devUser });
      setConfirm(false);
      sessions.reload();
      toastSuccess(t('settings.computerPolicy.reset.done', { sessions: receipt.sessions, profiles: receipt.profiles,
        logins: receipt.logins }));
    } catch (cause) {
      toastApiError(asApiError(cause));
    } finally {
      setBusy(false);
    }
  };
  const who = person ? refDisplay(person).label : t('settings.computerPolicy.reset.everyone');

  return (
    <>
      <section className={sectionClass} aria-label={t('settings.computerPolicy.sessions.title')}>
        <h3 className={sectionHeadingClass}>{t('settings.computerPolicy.sessions.title')}</h3>
        <p className="text-xs text-[var(--muted-foreground)]">{t('settings.computerPolicy.sessions.intro')}</p>
        {sessions.error && <ApiErrorBanner error={sessions.error} onRetry={sessions.reload} />}
        {sessions.data && sessions.data.items.length === 0 && (
          <p className="text-xs text-[var(--muted-foreground)]">{t('settings.computer.sessions.empty')}</p>
        )}
        {(sessions.data?.items ?? []).length > 0 && (
          <ul className="divide-y divide-[var(--border)] rounded-lg border border-[var(--border)]" data-testid="org-computers">
            {(sessions.data?.items ?? []).map((session) => (
              <li key={session.session_id} className="flex flex-wrap items-center gap-2 px-3 py-2.5 text-sm">
                <span className="min-w-0 flex-1">
                  <span className="block font-medium">
                    {t('settings.computerPolicy.sessions.row', { agent: refDisplay(session.agent_id).label,
                      person: refDisplay(session.principal_id).label })}
                  </span>
                  <span className="block truncate text-xs text-[var(--muted-foreground)]">
                    {session.kind === 'desktop' ? t('settings.computerPolicy.sessions.desktop') : t('settings.computerPolicy.sessions.browser')}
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

      <section className={sectionClass} aria-label={t('settings.computerPolicy.reset.title')}>
        <h3 className={sectionHeadingClass}>{t('settings.computerPolicy.reset.title')}</h3>
        <p className="text-xs text-[var(--muted-foreground)]">{t('settings.computerPolicy.reset.intro')}</p>
        <div className="flex flex-wrap items-end gap-3">
          <label className="text-xs font-medium">
            <span className="mb-1 block">{t('settings.computer.reset.agent')}</span>
            <select className="control min-w-48" value={agent} onChange={(event) => setAgent(event.target.value)}
              data-testid="admin-reset-agent">
              <option value="">{t('common.selectPlaceholder')}</option>
              {directory.agents.map((item) => <option key={item.agent_id} value={item.agent_id}>{item.name}</option>)}
            </select>
          </label>
          <label className="text-xs font-medium">
            <span className="mb-1 block">{t('settings.computerPolicy.reset.person')}</span>
            <select className="control min-w-48" value={person} onChange={(event) => setPerson(event.target.value)}>
              <option value="">{t('settings.computerPolicy.reset.everyone')}</option>
              {people.map((member) => <option key={member.member_id} value={member.member_id}>{member.display_name}</option>)}
            </select>
          </label>
          <label className="flex items-center gap-2 pb-2 text-xs">
            <input type="checkbox" className="h-4 w-4 accent-[var(--selected)]" checked={withLogins}
              onChange={(event) => setWithLogins(event.target.checked)} />
            {t('computer.fix.reset.withLogins')}
          </label>
          <button type="button" className="btn danger text-xs" disabled={!agent || busy} onClick={() => setConfirm(true)}>
            {t('computer.fix.reset.label')}
          </button>
        </div>
      </section>

      <Modal isOpen={confirm} onClose={() => setConfirm(false)} size="sm"
        title={t('settings.computerPolicy.reset.confirmTitle', { agent: refDisplay(agent).label })}
        footer={(
          <>
            <button type="button" className="btn ghost text-xs" onClick={() => setConfirm(false)}>{t('computer.cancel')}</button>
            <button type="button" className="btn danger text-xs" disabled={busy} onClick={() => void reset()}
              data-testid="admin-reset-confirm">
              {t('computer.fix.reset.label')}
            </button>
          </>
        )}>
        <p className="text-sm">{t(withLogins ? 'settings.computerPolicy.reset.bodyWithLogins' : 'settings.computerPolicy.reset.body',
          { agent: refDisplay(agent).label, who })}</p>
      </Modal>
    </>
  );
}
