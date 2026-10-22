import { useStreamUpdates } from '../../api/useWorkspaceStream';
import { useVisibleRevision } from '../../lib/pageVisibility';
import { useTabPanelActive } from '../common/TabPanel';
import { useEffect, useRef, useState } from 'react';
import { POLL_INTERVAL_MS, createRoutine, listRoutines, triggerRoutine, updateRoutine, type RoutineView } from '../../api/client';
import { defaultTargetAgent, useDirectory } from '../../api/useDirectory';
import { useApiResource } from '../../api/useApiResource';
import { useTranslation } from 'react-i18next';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { toastApiError, toastSuccess } from '../common/Toaster';
import { Dropdown } from '../common/Dropdown';
import { LoadingRegion } from '../common/Loading';
import { formatDateTime, formatDay } from '../../lib/locale';
import {
  FREQUENCIES, MAX_TIMES_PER_DAY, WEEKDAYS, commandFromDraft, describeSchedule, draftFromRoutine, emptyDraft, toggleWeekday,
  type RoutineDraft, type RoutineFrequency,
} from './routineSchedule';
import { RoutineWebhook } from './RoutineWebhook';

export { toggleWeekday } from './routineSchedule';

const STATE_BADGE = { active: 'green', paused: '', completed: 'info' } as const;

export function RoutinePanel({ devUser, onOpenConversation }: { devUser: string; onOpenConversation: (id: string) => void }) {
  const { t, i18n } = useTranslation();
  const timeLabel = (value?: string | null) => value ? formatDateTime(value, i18n.language) : t('routinePanel.never');
  const dayLabel = (value: string) => formatDay(value, i18n.language);
  const occurrenceLabel = (status: string) => i18n.exists(`routinePanel.occurrence.${status}`) ? t(`routinePanel.occurrence.${status}`) : status;
  const stream = useStreamUpdates();
  // Tab trình duyệt ẩn hoặc panel đang ẩn: không đọc lại theo event; hiện lại thì đọc bù một lần.
  const liveRevision = useVisibleRevision(stream.revision, useTabPanelActive());
  const { agents, members } = useDirectory();
  const agentLabel = (id: string) => agents.find(agent => agent.agent_id === id)?.name ?? id;
  const resource = useApiResource(signal => listRoutines({ devUser, signal }), [devUser, liveRevision], stream.status === 'fallback' ? POLL_INTERVAL_MS : undefined, `routines:${devUser}`);
  const [editing, setEditing] = useState<RoutineView | null | undefined>(undefined);
  const [draft, setDraft] = useState<RoutineDraft>(() => emptyDraft(defaultTargetAgent(agents, members)));
  const [webhookOf, setWebhookOf] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const active = useRef(true);
  const submitting = useRef(false);
  useEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  const reload = () => { setEditing(undefined); resource.reload(); };
  const edit = (routine: RoutineView | null) => {
    setEditing(routine);
    setDraft(routine ? draftFromRoutine(routine) : emptyDraft(defaultTargetAgent(agents, members)));
  };
  const patch = (changes: Partial<RoutineDraft>) => setDraft(current => ({ ...current, ...changes }));
  async function mutate(action: () => Promise<unknown>, message: string) {
    if (submitting.current) return;
    submitting.current = true; setBusy(true);
    try {
      await action();
      if (!active.current) return;
      setEditing(undefined); toastSuccess(message); resource.reload();
    } catch (cause) {
      if (active.current) toastApiError(cause);
    } finally {
      submitting.current = false;
      if (active.current) setBusy(false);
    }
  }
  const setPaused = (routine: RoutineView, paused: boolean) => void mutate(
    () => updateRoutine(routine.routine_id, { expected_version: routine.version, enabled: !paused }, { devUser }),
    t(paused ? 'routinePanel.pausedToast' : 'routinePanel.resumedToast'));
  const command = commandFromDraft(draft);
  const preview = command.schedule ? describeSchedule({ ...command, weekdays: command.weekdays ?? null }, t, dayLabel) : null;
  const frequencyOptions = FREQUENCIES.map(value => ({ value, label: t(`routinePanel.frequency.${value}`) }));
  const showsWeekdays = draft.frequency === 'daily' || draft.frequency === 'hourly';
  return <section className="space-y-3 text-xs" aria-label={t('routinePanel.title')}>
    <div className="flex items-center justify-between gap-2">
      <h3 className="font-semibold">{t('routinePanel.title')}</h3>
      <button type="button" className="btn ghost text-xs" onClick={reload} disabled={busy}>{t('common.reload')}</button>
    </div>
    <p className="text-[var(--muted-foreground)]">{t('routinePanel.intro')}</p>
    {resource.loading && <LoadingRegion loading label={t('routinePanel.loading')} />}
    {resource.error && <ApiErrorBanner error={resource.error} onRetry={reload} />}
    {!resource.error && resource.data?.items.length === 0 && <p>{t('routinePanel.empty')}</p>}
    {!resource.error && resource.data?.items.map(routine => {
      const state = routine.state ?? (routine.enabled ? 'active' : 'paused');
      return <article key={routine.routine_id} className="space-y-2 pb-3 border-b border-[var(--border)]" data-testid="routine-item">
        <div className="flex items-start justify-between gap-2">
          <strong className="break-words">{routine.task_content}</strong>
          <span className={`badge ${STATE_BADGE[state]} shrink-0`}>{t(`routinePanel.state.${state}`)}</span>
        </div>
        <p className="break-words">{agentLabel(routine.agent_id)}</p>
        <p>{describeSchedule(routine, t, dayLabel)}</p>
        <p className="text-[var(--muted-foreground)]">
          {state === 'completed' && <>{t('routinePanel.completedAt', { time: timeLabel(routine.completed_at) })}<br /></>}
          {state === 'active' && <>{t('routinePanel.next', { time: timeLabel(routine.next_scheduled_at) })}<br /></>}
          {t('routinePanel.last', { time: timeLabel(routine.last_occurrence_at) })}{routine.last_occurrence_status ? ` · ${occurrenceLabel(routine.last_occurrence_status)}` : ''}
        </p>
        <div className="flex gap-2 flex-wrap">
          <button type="button" className="btn ghost text-xs" disabled={busy} onClick={() => edit(routine)} aria-label={t('routinePanel.editLabel', { name: routine.task_content })}>{t(state === 'completed' ? 'routinePanel.reschedule' : 'routinePanel.edit')}</button>
          <button type="button" className="btn primary text-xs" disabled={busy} onClick={() => void mutate(async () => { const receipt = await triggerRoutine(routine.routine_id, { devUser }); if (active.current && receipt.conversation_id) onOpenConversation(receipt.conversation_id); }, t('routinePanel.runQueued'))} aria-label={t('routinePanel.runNowLabel', { name: routine.task_content })}>{t('routinePanel.runNow')}</button>
          {state === 'active' && <button type="button" className="btn ghost text-xs" disabled={busy} onClick={() => setPaused(routine, true)} aria-label={t('routinePanel.pauseLabel', { name: routine.task_content })}>{t('routinePanel.pause')}</button>}
          {state === 'paused' && <button type="button" className="btn ghost text-xs" disabled={busy} onClick={() => setPaused(routine, false)} aria-label={t('routinePanel.resumeLabel', { name: routine.task_content })}>{t('routinePanel.resume')}</button>}
          {routine.conversation_id && <button type="button" className="btn ghost text-xs" onClick={() => onOpenConversation(routine.conversation_id!)}>{t('routinePanel.openConversation')}</button>}
          <button type="button" className="btn ghost text-xs" aria-expanded={webhookOf === routine.routine_id} onClick={() => setWebhookOf(webhookOf === routine.routine_id ? null : routine.routine_id)} aria-label={t('routinePanel.webhook.toggleLabel', { name: routine.task_content })}>
            {t('routinePanel.webhook.title')}{routine.webhook ? ` · ${t('routinePanel.webhook.on')}` : ''}
          </button>
        </div>
        {state === 'paused' && <p className="text-[var(--muted-foreground)]">{t('routinePanel.disabledHint')}</p>}
        {state === 'completed' && <p className="text-[var(--muted-foreground)]">{t('routinePanel.completedHint')}</p>}
        {webhookOf === routine.routine_id && <RoutineWebhook routine={routine} devUser={devUser} onChanged={() => resource.reload()} />}
      </article>;
    })}
    {editing === undefined ? <button type="button" className="btn primary text-xs" disabled={busy || Boolean(resource.error)} onClick={() => edit(null)}>{t('routinePanel.create')}</button> :
      <form className="space-y-3" onSubmit={event => {
        event.preventDefault();
        if (!command.task_content || !command.schedule) return;
        void mutate(() => editing ? updateRoutine(editing.routine_id, { ...command, expected_version: editing.version }, { devUser }) : createRoutine(command, { devUser }), t(editing ? 'routinePanel.saved' : 'routinePanel.created'));
      }}>
        <h3 className="font-semibold">{t(editing ? 'routinePanel.editTitle' : 'routinePanel.newTitle')}</h3>
        <fieldset disabled={busy} className="space-y-3 min-w-0">
          <div className="space-y-1"><span className="block">{t('routinePanel.agent')}</span><Dropdown width="full" showCheckmark aria-label={t('routinePanel.agent')} value={draft.agent_id} onChange={agent_id => patch({ agent_id })} options={[...(agents.some(agent => agent.agent_id === draft.agent_id) ? [] : [{ value: draft.agent_id, label: draft.agent_id || '—' }]), ...agents.map(agent => ({ value: agent.agent_id, label: agent.name }))]} /></div>
          <label className="block space-y-1"><span>{t('routinePanel.content')}</span><textarea className="control w-full !h-auto min-h-20" required value={draft.task_content} onChange={event => patch({ task_content: event.target.value })} /></label>
          <div className="space-y-1"><span className="block">{t('routinePanel.frequencyLabel')}</span><Dropdown width="full" showCheckmark aria-label={t('routinePanel.frequencyLabel')} value={draft.frequency} onChange={value => patch({ frequency: value as RoutineFrequency, times: value === 'daily' ? draft.times : draft.times.slice(0, 1) })} options={frequencyOptions} /></div>
          {draft.frequency === 'daily' ? <fieldset className="space-y-1" data-testid="routine-times"><legend>{t('routinePanel.times')}</legend>
            {draft.times.map((time, index) => <div key={index} className="flex items-center gap-2">
              <input className="control w-full" type="time" required value={time} aria-label={t('routinePanel.timeN', { n: index + 1 })} onChange={event => patch({ times: draft.times.map((item, i) => i === index ? event.target.value : item) })} />
              {draft.times.length > 1 && <button type="button" className="btn ghost text-xs" onClick={() => patch({ times: draft.times.filter((_, i) => i !== index) })} aria-label={t('routinePanel.removeTime', { n: index + 1 })}>{t('routinePanel.remove')}</button>}
            </div>)}
            {draft.times.length < MAX_TIMES_PER_DAY && <button type="button" className="btn ghost text-xs" onClick={() => patch({ times: [...draft.times, '17:00'] })}>{t('routinePanel.addTime')}</button>}
          </fieldset> : <label className="block space-y-1"><span>{t(draft.frequency === 'hourly' ? 'routinePanel.startTime' : 'routinePanel.schedule')}</span><input className="control w-full" type="time" required value={draft.times[0] ?? ''} onChange={event => patch({ times: [event.target.value] })} /></label>}
          {draft.frequency === 'hourly' && <div className="grid grid-cols-2 gap-2">
            <label className="block space-y-1"><span>{t('routinePanel.everyHours')}</span><input className="control w-full" type="number" min={1} max={12} required value={draft.every_hours} onChange={event => patch({ every_hours: Number(event.target.value) })} /></label>
            <label className="block space-y-1"><span>{t('routinePanel.untilTime')}</span><input className="control w-full" type="time" value={draft.until_time} onChange={event => patch({ until_time: event.target.value })} /></label>
          </div>}
          {draft.frequency === 'monthly' && <label className="block space-y-1"><span>{t('routinePanel.monthDay')}</span><input className="control w-full" type="number" min={1} max={31} required value={draft.month_day} onChange={event => patch({ month_day: Number(event.target.value) })} /><span className="text-[var(--muted-foreground)]">{t('routinePanel.monthDayHint')}</span></label>}
          {draft.frequency === 'once' && <label className="block space-y-1"><span>{t('routinePanel.runOn')}</span><input className="control w-full" type="date" required value={draft.run_on} onChange={event => patch({ run_on: event.target.value })} /></label>}
          {showsWeekdays && <fieldset className="space-y-1" data-testid="routine-weekdays"><legend>{t('routinePanel.weekdays')}</legend>
            <div className="flex flex-wrap gap-2">{WEEKDAYS.map(day => <label key={day} className="flex items-center gap-1"><input type="checkbox" checked={(draft.weekdays ?? []).includes(day)} onChange={() => patch({ weekdays: toggleWeekday(draft.weekdays, day) })} aria-label={t(`routinePanel.weekday${day}`)} />{t(`routinePanel.weekday${day}`)}</label>)}</div>
            <span className="text-[var(--muted-foreground)]">{t('routinePanel.weekdaysHint')}</span>
          </fieldset>}
          {draft.frequency !== 'once' && <label className="block space-y-1"><span>{t('routinePanel.endsOn')}</span><input className="control w-full" type="date" value={draft.ends_on} onChange={event => patch({ ends_on: event.target.value })} /><span className="text-[var(--muted-foreground)]">{t('routinePanel.endsOnHint')}</span></label>}
          <label className="block space-y-1"><span>{t('routinePanel.timezone')}</span><input className="control w-full" required value={draft.timezone} onChange={event => patch({ timezone: event.target.value })} placeholder="Asia/Ho_Chi_Minh" /></label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={draft.enabled} onChange={event => patch({ enabled: event.target.checked })} /> {t('routinePanel.enable')}</label>
          {preview && <p className="text-[var(--muted-foreground)]" data-testid="routine-preview" aria-live="polite">{t('routinePanel.preview', { text: preview })}</p>}
          <div className="flex gap-2"><button className="btn primary text-xs" type="submit">{busy ? t('routinePanel.saving') : t('routinePanel.save')}</button><button className="btn ghost text-xs" type="button" onClick={() => setEditing(undefined)}>{t('routinePanel.cancel')}</button></div>
        </fieldset>
      </form>}
  </section>;
}
