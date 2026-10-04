/**
 * Thẻ việc (luồng) của agent ở luồng chính (Spec 055 §3; wireframe phòng kiểu Slack đã duyệt 04/10). Mỗi lần agent giao
 * việc là một thẻ đứng đúng lúc giao, như tin mở luồng của Slack:
 *
 *   ┌ @A02 Tình trạng xe  <brief một dòng>
 *   └ [A2] ✓ 9 bước · trả lời cuối 11:02 · Xem luồng        (xong)
 *          ◌ đang làm · đọc trạng thái cổng ST01 · Xem luồng   (đang chạy — vòng quay chỉ khi agent đang làm)
 *          ◷ Đang chờ bạn trả lời · Xem luồng                   (chờ người — đồng hồ tĩnh)
 *          ✕ đã dừng · Xem luồng                                (dừng / lỗi)
 *
 * Bấm thẻ mở khung luồng bên phải (brief, các bước "⎿", điều hướng, kết quả của con). Điều hướng, câu tiến độ và kết
 * quả của con chỉ nằm trong luồng (không thành dòng riêng ở luồng chính). Hội thoại cũ (trước tin giao việc) dựng thẻ từ
 * assignment, không cần message.
 */
import React from 'react';
import { useTranslation } from 'react-i18next';
import { Clock } from 'lucide';
import type { AgentThreadSummary, RunView } from '../../api/client';
import { useRunActivity } from '../../api/useRunActivity';
import { MorphIcon } from '../common/MorphIcon';
import { useHolderLabel } from './AgentThreads';
import { useRefDisplay } from './identityDisplay';
import { AgentRefAvatar } from './AgentAvatar';
import { isProviderWait, ProviderDownStatus } from './ProviderStatus';
import { Mention } from './Mentions';
import { taskLiveStatus, toolSteps, useSharedActivity } from './liveStatus';
import { formatDuration } from './runTree';
import { ContinuesPreviousWork } from './ParentDialogue';
import { formatClock } from './MessageRow';
import { followUpState, type FollowUp } from './followUps';

/** Run con đang chạy thật (không chờ người/provider): đọc dòng hoạt động để biết tool hiện tại. */
function isLive(thread: AgentThreadSummary, child: RunView | undefined): boolean {
  return thread.status === 'working' && !isProviderWait(child)
    && (!child || ['running', 'queued', 'waiting_children'].includes(child.status));
}

export function Spinner() {
  return <span aria-hidden="true" className="spin" />;
}

export function WaitClock() {
  return <MorphIcon icon={Clock} size={13} className="flex-none text-[var(--amber)]" />;
}

/**
 * Trạng thái sống của một việc. `variant = 'card'` (thẻ ở luồng chính): xong thì "✓ N bước · trả lời cuối HH:mm";
 * `'meta'` (dòng "Trạng thái" của khung luồng): "Xong · N bước · thời lượng". Không bao giờ hiện giới hạn bước.
 */
export function TaskStatus({ thread, runs, viewer, variant = 'card' }: {
  thread: AgentThreadSummary;
  runs: Record<string, RunView>;
  viewer: string;
  variant?: 'card' | 'meta';
}) {
  const { t } = useTranslation();
  const holderLabel = useHolderLabel(viewer);
  const refDisplay = useRefDisplay();
  const child = thread.child_run_id ? runs[thread.child_run_id] : undefined;
  const live = isLive(thread, child);
  const activity = useRunActivity(thread.root_run_id, viewer, live, live);
  const shared = useSharedActivity(`${viewer}:${thread.root_run_id}`);
  const items = activity.view?.items ?? shared ?? [];
  const steps = thread.child_run_id ? toolSteps(items, thread.child_run_id) : 0;
  const stepsLabel = steps ? t('room.steps', { count: steps }) : '';
  const duration = formatDuration(Date.parse(thread.updated_at) - Date.parse(thread.created_at));
  const join = (...parts: string[]) => parts.filter(Boolean).join(' · ');
  let icon: React.ReactNode = null;
  let body: React.ReactNode;
  let tone = 'text-[var(--muted-foreground)]';
  if (thread.status === 'working' && isProviderWait(child)) {
    body = <ProviderDownStatus run={child!} />;
  } else if (thread.status === 'working') {
    const status = thread.child_run_id ? taskLiveStatus(items, thread.child_run_id, t) : null;
    const doing = child?.status === 'waiting_children' ? t('activity.childDelegating') : status?.activity ?? '';
    icon = <Spinner />;
    body = variant === 'meta' ? join(t('room.working'), stepsLabel, doing) : join(t('room.running'), doing);
  } else if (thread.status === 'waiting_parent') {
    // Spec 055 §5: con đang hỏi cha ("A02 đang hỏi A01").
    icon = <WaitClock />;
    body = t('room.askingParent', { from: refDisplay(thread.to_agent_ref).label, to: refDisplay(thread.from_agent_ref).label });
    tone = 'text-[var(--amber)]';
  } else if (thread.status === 'waiting_human') {
    icon = <WaitClock />;
    body = holderLabel(thread);
    tone = thread.with_ref === viewer ? 'font-medium text-[var(--amber)]' : 'text-[var(--amber)]';
  } else if (thread.status === 'failed') {
    icon = <span aria-hidden="true" className="text-[var(--red)]">✕</span>;
    body = thread.with_state === 'stopped' ? t('room.stopped') : t('room.failed');
    tone = 'text-[var(--red)]';
  } else {
    icon = <span aria-hidden="true" className="text-[var(--green)]">✓</span>;
    const head = thread.status === 'partial' ? t('room.partial') : variant === 'meta' ? t('room.done') : '';
    body = variant === 'meta' ? join(head, stepsLabel, duration)
      : join(head, stepsLabel, t('room.lastReply', { time: formatClock(thread.updated_at) }));
  }
  return (
    <span data-testid="task-status" data-status={thread.status}
      className={`inline-flex min-w-0 items-center gap-1.5 ${tone}`}>
      {icon}
      <span className="min-w-0 truncate">{body}</span>
    </span>
  );
}

/** Trạng thái sống của lượt tiếp nối (nhắn tiếp trong luồng): vòng quay khi agent đang làm, đồng hồ khi chờ người. */
export function FollowUpStatus({ followUp, runs, viewer }: { followUp: FollowUp; runs: Record<string, RunView>; viewer: string }) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const state = followUpState(followUp, runs);
  let icon: React.ReactNode;
  let body: string;
  let tone = 'text-[var(--muted-foreground)]';
  if (state.kind === 'queued') {
    icon = <Spinner />;
    body = t('activity.queuedShort');
  } else if (state.kind === 'working') {
    icon = <Spinner />;
    body = t('room.running');
  } else if (state.kind === 'waiting') {
    icon = <WaitClock />;
    tone = 'text-[var(--amber)]';
    body = state.reason === 'approval' ? t('threads.with.approvalAnyone')
      : state.reason === 'paused' ? t('activity.paused', { progress: '' })
      : !state.person || state.person === viewer ? t('activity.waitingYouAnswer')
      : t('activity.waitingAnswer', { name: refDisplay(state.person).label });
  } else if (state.kind === 'failed') {
    icon = <span aria-hidden="true" className="text-[var(--red)]">✕</span>;
    tone = 'text-[var(--red)]';
    body = state.stopped ? t('room.stopped') : t('room.failed');
  } else {
    icon = <span aria-hidden="true" className="text-[var(--green)]">✓</span>;
    body = state.at ? t('room.lastReply', { time: formatClock(state.at) }) : t('room.done');
  }
  return (
    <span data-testid="follow-up-status" data-state={state.kind} className={`inline-flex min-w-0 items-center gap-1.5 ${tone}`}>
      {icon}
      <span className="min-w-0 truncate">{body}</span>
    </span>
  );
}

/** Thẻ việc ở luồng chính; bấm mở khung luồng. `active`: luồng đang mở bên phải. `followUps`: các lượt nhắn tiếp trong
 * luồng — thẻ nói "N trao đổi tiếp" + trạng thái lượt mới nhất (tin của chúng không ở luồng chính). */
export function TaskCard({ thread, runs, viewer, active = false, followUps = [], onOpen }: {
  thread: AgentThreadSummary;
  runs: Record<string, RunView>;
  viewer: string;
  active?: boolean;
  followUps?: FollowUp[];
  onOpen: (thread: AgentThreadSummary) => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const names = { from: refDisplay(thread.from_agent_ref).label, to: refDisplay(thread.to_agent_ref).label };
  return (
    <section aria-label={t('room.taskRegion', names)} data-testid="task-line" data-thread={thread.thread_id}>
      <button type="button" className="task-card" onClick={() => onOpen(thread)} aria-pressed={active}
        title={thread.objective_preview}>
        <span data-testid="task-head" className="flex min-w-0 items-baseline gap-2 text-[length:var(--chat-small)]">
          <span className="flex-none"><Mention refId={`agent:${thread.to_agent_ref}`} /></span>
          <span className="min-w-0 flex-1 truncate text-[var(--foreground)]">{thread.objective_preview}</span>
          <ContinuesPreviousWork thread={thread} />
        </span>
        <span className="mt-1 flex min-w-0 items-center gap-2 text-[length:var(--chat-small)]">
          <AgentRefAvatar agentRef={thread.to_agent_ref} size={16} />
          <TaskStatus thread={thread} runs={runs} viewer={viewer} />
          <span aria-hidden="true" className="text-[var(--muted-foreground)]">·</span>
          <span className="flex-none font-semibold text-[var(--blue)]">{t('room.viewThread')}</span>
        </span>
        {followUps.length > 0 && (
          <span data-testid="task-followups" className="mt-1 flex min-w-0 items-center gap-2 text-[length:var(--chat-small)] text-[var(--muted-foreground)]">
            <span aria-hidden="true" className="select-none font-mono">↳</span>
            <span className="flex-none">{t('room.followUps', { count: followUps.length })}</span>
            <span aria-hidden="true">·</span>
            <FollowUpStatus followUp={followUps[followUps.length - 1]} runs={runs} viewer={viewer} />
          </span>
        )}
      </button>
    </section>
  );
}
