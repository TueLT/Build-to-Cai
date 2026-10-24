import { useEffect, useRef, useState, type ReactElement } from 'react';
import { useTranslation } from 'react-i18next';
import {
  POLL_INTERVAL_MS, getActivity, updateRoutine, type ActivityWorkItem, type RoutineView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { useDirectory } from '../../api/useDirectory';
import { useStreamUpdates } from '../../api/useWorkspaceStream';
import { formatDateTime, formatDay, formatRelativeTime } from '../../lib/locale';
import { useVisibleRevision } from '../../lib/pageVisibility';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion } from '../common/Loading';
import { useTabPanelActive } from '../common/TabPanel';
import { toastApiError, toastSuccess } from '../common/Toaster';
import { COMPLETED_MAX, COMPLETED_STEP, STATE_BADGE, stopWork, workTime, workTitle } from './activityModel';
import { describeSchedule } from './routineSchedule';

type Section = 'in_progress' | 'scheduled' | 'completed';

/**
 * Spec 166 (AC-1): hoạt động của chính người dùng — Đang làm, Đã lên lịch, Đã xong — cho mọi agent (`agentId` rỗng) hoặc
 * một agent (tab Hoạt động của hồ sơ agent). Dừng việc và tạm dừng lịch là hai nút riêng (RT-9).
 */
export function ActivityPanel({ devUser, agentId, onOpenConversation, onOpenRoutines }: {
  devUser: string;
  agentId?: string;
  onOpenConversation: (conversationId: string) => void;
  /** Mở tab Routine để sửa lịch (không có thì không hiện nút). */
  onOpenRoutines?: () => void;
}) {
  const { t, i18n } = useTranslation();
  const stream = useStreamUpdates();
  const liveRevision = useVisibleRevision(stream.revision, useTabPanelActive());
  const { agents } = useDirectory();
  const agentName = (id: string) => agents.find(agent => agent.agent_id === id)?.name ?? id;
  const [limit, setLimit] = useState(COMPLETED_STEP);
  useEffect(() => setLimit(COMPLETED_STEP), [agentId]);
  const resource = useApiResource(
    signal => getActivity({ agentId, limit }, { devUser, signal }),
    [devUser, agentId, limit, liveRevision],
    stream.status === 'fallback' ? POLL_INTERVAL_MS : undefined,
    `activity:${devUser}:${agentId ?? ''}:${limit}`,
  );
  const [confirming, setConfirming] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);

  async function run(key: string, action: () => Promise<unknown>, message: string) {
    if (busy) return;
    setBusy(key);
    try {
      await action();
      if (!mounted.current) return;
      toastSuccess(message);
      setConfirming(null);
      resource.reload();
    } catch (cause) {
      if (mounted.current) toastApiError(cause);
    } finally {
      if (mounted.current) setBusy(null);
    }
  }

  const stop = (item: ActivityWorkItem) => {
    const call = stopWork(item, { devUser });
    if (call) void run(item.request_id, () => call, t('activityView.stopped'));
  };
  const pauseSchedule = (routine: RoutineView) => void run(routine.routine_id,
    () => updateRoutine(routine.routine_id, { expected_version: routine.version, enabled: false }, { devUser }),
    t('activityView.schedulePaused'));

  const data = resource.data;
  const timeText = (value: string) => `${formatRelativeTime(value, i18n.language)} (${formatDateTime(value, i18n.language)})`;

  const workRow = (item: ActivityWorkItem) => {
    const time = workTime(item);
    const title = workTitle(item);
    return <li key={item.request_id} className="space-y-1 border-b border-[var(--border)] pb-3" data-testid="activity-item">
      <div className="flex items-start justify-between gap-2">
        <strong className="min-w-0 break-words">{title}</strong>
        <span className={`badge ${STATE_BADGE[item.state]} shrink-0`}>{t(`activityView.state.${item.state}`)}</span>
      </div>
      <p className="text-[var(--muted-foreground)]">
        {!agentId && <>{agentName(item.agent_id)} · </>}
        {item.task_number ? <>{t('activityView.taskNumber', { n: item.task_number })} · </> : null}
        {item.routine_id ? <>{t('activityView.fromRoutine')} · </> : null}
        {t(`activityView.${time.key}`, { time: timeText(time.value) })}
      </p>
      {item.text && item.text !== title && <p className="break-words">{item.text}</p>}
      {confirming === item.request_id ? <div role="group" aria-label={t('activityView.stop')} className="flex flex-wrap items-center gap-2">
        <span>{t('activityView.stopConfirm', { name: agentName(item.agent_id) })}</span>
        <button type="button" className="btn primary text-xs" disabled={busy !== null} onClick={() => stop(item)}>{t('activityView.stopYes')}</button>
        <button type="button" className="btn ghost text-xs" onClick={() => setConfirming(null)}>{t('activityView.stopNo')}</button>
      </div> : <div className="flex flex-wrap gap-2">
        {/* Nút có viền (polish bước 8): nút ghost trên trang danh sách trông như chữ thường và lệch lề với dòng chữ trên. */}
        <button type="button" className="btn !h-7 text-xs" onClick={() => onOpenConversation(item.conversation_id)}
          aria-label={t('activityView.openLabel', { title })}>{t('activityView.open')}</button>
        {item.stop && <button type="button" className="btn !h-7 text-xs" disabled={busy !== null}
          onClick={() => setConfirming(item.request_id)} aria-label={t('activityView.stopLabel', { title })}>{t('activityView.stop')}</button>}
      </div>}
    </li>;
  };

  const scheduledRow = (routine: RoutineView) => <li key={routine.routine_id} className="space-y-1 border-b border-[var(--border)] pb-3" data-testid="activity-scheduled">
    <strong className="block break-words">{routine.task_content}</strong>
    <p className="text-[var(--muted-foreground)]">
      {!agentId && <>{agentName(routine.agent_id)} · </>}
      {describeSchedule(routine, t, (value: string) => formatDay(value, i18n.language))}
    </p>
    {routine.next_scheduled_at && <p>{t('activityView.nextRun', { time: timeText(routine.next_scheduled_at) })}</p>}
    <div className="flex flex-wrap gap-2">
      {routine.conversation_id && <button type="button" className="btn !h-7 text-xs" onClick={() => onOpenConversation(routine.conversation_id!)}
        aria-label={t('activityView.openLabel', { title: routine.task_content })}>{t('activityView.open')}</button>}
      <button type="button" className="btn !h-7 text-xs" disabled={busy !== null} onClick={() => pauseSchedule(routine)}
        aria-label={t('activityView.pauseScheduleLabel', { title: routine.task_content })}>{t('activityView.pauseSchedule')}</button>
      {onOpenRoutines && <button type="button" className="btn !h-7 text-xs" onClick={onOpenRoutines}>{t('activityView.editSchedule')}</button>}
    </div>
  </li>;

  const section = (key: Section, items: ReactElement[], empty: string, footer?: ReactElement | null) =>
    <section key={key} className="space-y-2" aria-labelledby={`activity-${key}-${agentId ?? 'all'}`}>
      <h3 id={`activity-${key}-${agentId ?? 'all'}`} className="font-semibold">
        {t(`activityView.section.${key}`)} <span className="text-[var(--muted-foreground)] font-normal">({items.length})</span>
      </h3>
      {items.length ? <ul className="space-y-3">{items}</ul> : <p className="text-[var(--muted-foreground)]">{empty}</p>}
      {footer}
    </section>;

  const moreCompleted = data?.next_cursor
    ? limit < COMPLETED_MAX
      ? <button type="button" className="btn ghost text-xs" disabled={resource.loading} onClick={() => setLimit(limit + COMPLETED_STEP)}>{t('activityView.loadMore')}</button>
      : <p className="text-[var(--muted-foreground)]">{t('activityView.olderInConversations')}</p>
    : null;

  return <div className="space-y-5 text-xs" data-testid="activity-panel">
    {resource.loading && !data && <LoadingRegion loading label={t('activityView.loading')} />}
    {resource.error && <ApiErrorBanner error={resource.error} onRetry={resource.reload} />}
    {data && <>
      {section('in_progress', data.in_progress.map(workRow), t('activityView.empty.in_progress'))}
      {section('scheduled', data.scheduled.map(scheduledRow), t('activityView.empty.scheduled'))}
      {section('completed', data.completed.map(workRow), t('activityView.empty.completed'), moreCompleted)}
    </>}
  </div>;
}
