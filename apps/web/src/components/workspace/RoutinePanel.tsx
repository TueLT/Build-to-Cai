import { useStreamUpdates } from '../../api/useWorkspaceStream';
import { useVisibleRevision } from '../../lib/pageVisibility';
import { useTabPanelActive } from '../common/TabPanel';
import { useEffect, useRef, useState } from 'react';
import { asApiError, ApiError, POLL_INTERVAL_MS, createRoutine, listRoutines, triggerRoutine, updateRoutine, type CreateRoutineCommand, type RoutineView } from '../../api/client';
import { defaultTargetAgent, useDirectory } from '../../api/useDirectory';
import { useApiResource } from '../../api/useApiResource';
import { useTranslation } from 'react-i18next';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { Dropdown } from '../common/Dropdown';
import { LoadingRegion } from '../common/Loading';
import { formatDateTime } from '../../lib/locale';

const emptyDraft = (agentId: string): CreateRoutineCommand => ({ agent_id: agentId, task_content: '', schedule: '09:00', timezone: 'Asia/Ho_Chi_Minh', weekdays: null, enabled: false });
/** Spec 063 §3 (C4): ngày trong tuần theo ISO (1 = thứ Hai … 7 = Chủ nhật); rỗng/null = mọi ngày. */
const WEEKDAYS = [1, 2, 3, 4, 5, 6, 7];

export function toggleWeekday(current: number[] | null | undefined, day: number): number[] | null {
  const set = new Set(current ?? []);
  if (set.has(day)) set.delete(day); else set.add(day);
  const days = [...set].sort((a, b) => a - b);
  return days.length === 0 || days.length === 7 ? null : days;
}

export function RoutinePanel({ devUser, onOpenConversation }: { devUser: string; onOpenConversation: (id: string) => void }) {
  const { t, i18n } = useTranslation();
  const timeLabel = (value?: string | null) => value ? formatDateTime(value, i18n.language) : t('routinePanel.never');
  const occurrenceLabel = (status: string) => i18n.exists(`routinePanel.occurrence.${status}`) ? t(`routinePanel.occurrence.${status}`) : status;
  const stream = useStreamUpdates();
  // Tab trình duyệt ẩn hoặc panel đang ẩn: không đọc lại theo event; hiện lại thì đọc bù một lần.
  const liveRevision = useVisibleRevision(stream.revision, useTabPanelActive());
  const { agents, members } = useDirectory();
  const agentLabel = (id: string) => agents.find(agent => agent.agent_id === id)?.name ?? id;
  const resource = useApiResource(signal => listRoutines({ devUser, signal }), [devUser, liveRevision], stream.status === 'fallback' ? POLL_INTERVAL_MS : undefined, `routines:${devUser}`);
  const [editing, setEditing] = useState<RoutineView | null | undefined>(undefined);
  const [draft, setDraft] = useState<CreateRoutineCommand>(() => emptyDraft(defaultTargetAgent(agents, members)));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [notice, setNotice] = useState('');
  const active = useRef(true);
  const submitting = useRef(false);
  useEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  const reload = () => { setError(null); setEditing(undefined); resource.reload(); };
  const edit = (routine: RoutineView | null) => {
    setEditing(routine); setError(null); setNotice('');
    setDraft(routine ? { agent_id: routine.agent_id, task_content: routine.task_content, schedule: routine.schedule, timezone: routine.timezone, weekdays: routine.weekdays ?? null, enabled: routine.enabled } : emptyDraft(defaultTargetAgent(agents, members)));
  };
  async function mutate(action: () => Promise<unknown>, message: string) {
    if (submitting.current) return;
    submitting.current = true; setBusy(true); setError(null); setNotice('');
    try {
      await action();
      if (!active.current) return;
      setEditing(undefined); setNotice(message); resource.reload();
    } catch (cause) {
      if (active.current) setError(asApiError(cause));
    } finally {
      submitting.current = false;
      if (active.current) setBusy(false);
    }
  }
  return <section className="space-y-3 text-xs" aria-label={t('routinePanel.title')}>
    <div className="flex items-center justify-between gap-2">
      <h3 className="font-semibold">{t('routinePanel.title')}</h3>
      <button type="button" className="btn ghost text-xs" onClick={reload} disabled={busy}>{t('common.reload')}</button>
    </div>
    <p className="text-[var(--muted-foreground)]">{t('routinePanel.intro')}</p>
    {resource.loading && <LoadingRegion loading label={t('routinePanel.loading')} />}
    {(error || resource.error) && <ApiErrorBanner error={(error || resource.error)!} onRetry={reload} />}
    {notice && <p role="status" className="text-[var(--foreground)]">{notice}</p>}
    {!resource.error && resource.data?.items.length === 0 && <p>{t('routinePanel.empty')}</p>}
    {!resource.error && resource.data?.items.map(routine => <article key={routine.routine_id} className="space-y-2 pb-3 border-b border-[var(--border)]">
      <div className="flex items-start justify-between gap-2">
        <strong className="break-words">{routine.task_content}</strong>
        <span className={`badge ${routine.enabled ? 'green' : ''} shrink-0`}>{t(routine.enabled ? 'routinePanel.enabled' : 'routinePanel.disabled')}</span>
      </div>
      <p className="break-words">{agentLabel(routine.agent_id)}</p>
      <p>{routine.weekdays?.length
        ? t('routinePanel.weekly', { time: routine.schedule, timezone: routine.timezone, days: routine.weekdays.map(day => t(`routinePanel.weekday${day}`)).join(', ') })
        : t('routinePanel.daily', { time: routine.schedule, timezone: routine.timezone })}</p>
      <p className="text-[var(--muted-foreground)]">{t('routinePanel.next', { time: timeLabel(routine.next_scheduled_at) })}<br />{t('routinePanel.last', { time: timeLabel(routine.last_occurrence_at) })}{routine.last_occurrence_status ? ` · ${occurrenceLabel(routine.last_occurrence_status)}` : ''}</p>
      <div className="flex gap-2 flex-wrap">
        <button type="button" className="btn ghost text-xs" disabled={busy} onClick={() => edit(routine)} aria-label={t('routinePanel.editLabel', { name: routine.task_content })}>{t('routinePanel.edit')}</button>
        <button type="button" className="btn primary text-xs" disabled={busy} onClick={() => void mutate(async () => { const receipt = await triggerRoutine(routine.routine_id, { devUser }); if (active.current && receipt.conversation_id) onOpenConversation(receipt.conversation_id); }, t('routinePanel.runQueued'))} aria-label={t('routinePanel.runNowLabel', { name: routine.task_content })}>{t('routinePanel.runNow')}</button>
        {routine.conversation_id && <button type="button" className="btn ghost text-xs" onClick={() => onOpenConversation(routine.conversation_id!)}>{t('routinePanel.openConversation')}</button>}
      </div>
      {!routine.enabled && <p className="text-[var(--muted-foreground)]">{t('routinePanel.disabledHint')}</p>}
    </article>)}
    {editing === undefined ? <button type="button" className="btn primary text-xs" disabled={busy || Boolean(resource.error)} onClick={() => edit(null)}>{t('routinePanel.create')}</button> :
      <form className="space-y-3" onSubmit={event => {
        event.preventDefault();
        if (!draft.task_content.trim()) return;
        void mutate(() => editing ? updateRoutine(editing.routine_id, { ...draft, task_content: draft.task_content.trim(), expected_version: editing.version }, { devUser }) : createRoutine({ ...draft, task_content: draft.task_content.trim() }, { devUser }), t(editing ? 'routinePanel.saved' : 'routinePanel.created'));
      }}>
        <h3 className="font-semibold">{t(editing ? 'routinePanel.editTitle' : 'routinePanel.newTitle')}</h3>
        <fieldset disabled={busy} className="space-y-3 min-w-0">
          <div className="space-y-1"><span className="block">{t('routinePanel.agent')}</span><Dropdown width="full" showCheckmark aria-label={t('routinePanel.agent')} value={draft.agent_id} onChange={agent_id => setDraft({ ...draft, agent_id })} options={[...(agents.some(agent => agent.agent_id === draft.agent_id) ? [] : [{ value: draft.agent_id, label: draft.agent_id || '—' }]), ...agents.map(agent => ({ value: agent.agent_id, label: agent.name }))]} /></div>
          <label className="block space-y-1"><span>{t('routinePanel.content')}</span><textarea className="control w-full !h-auto min-h-20" required value={draft.task_content} onChange={event => setDraft({ ...draft, task_content: event.target.value })} /></label>
          <label className="block space-y-1"><span>{t('routinePanel.schedule')}</span><input className="control w-full" type="time" required value={draft.schedule} onChange={event => setDraft({ ...draft, schedule: event.target.value })} /></label>
          <fieldset className="space-y-1" data-testid="routine-weekdays"><legend>{t('routinePanel.weekdays')}</legend>
            <div className="flex flex-wrap gap-2">{WEEKDAYS.map(day => <label key={day} className="flex items-center gap-1"><input type="checkbox" checked={(draft.weekdays ?? []).includes(day)} onChange={() => setDraft({ ...draft, weekdays: toggleWeekday(draft.weekdays, day) })} aria-label={t(`routinePanel.weekday${day}`)} />{t(`routinePanel.weekday${day}`)}</label>)}</div>
            <span className="text-[var(--muted-foreground)]">{t('routinePanel.weekdaysHint')}</span>
          </fieldset>
          <label className="block space-y-1"><span>{t('routinePanel.timezone')}</span><input className="control w-full" required value={draft.timezone} onChange={event => setDraft({ ...draft, timezone: event.target.value })} placeholder="Asia/Ho_Chi_Minh" /></label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={draft.enabled} onChange={event => setDraft({ ...draft, enabled: event.target.checked })} /> {t('routinePanel.enable')}</label>
          <div className="flex gap-2"><button className="btn primary text-xs" type="submit">{busy ? t('routinePanel.saving') : t('routinePanel.save')}</button><button className="btn ghost text-xs" type="button" onClick={() => setEditing(undefined)}>{t('routinePanel.cancel')}</button></div>
        </fieldset>
      </form>}
  </section>;
}
