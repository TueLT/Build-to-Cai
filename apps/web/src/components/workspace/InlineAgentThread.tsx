import React from 'react';
import { useTranslation } from 'react-i18next';
import { Clock } from 'lucide';
import type { AgentThreadSummary, RunView } from '../../api/client';
import { useRunActivity } from '../../api/useRunActivity';
import { MorphIcon } from '../common/MorphIcon';
import { WorkingDot } from '../common/Loading';
import { useHolderLabel } from './AgentThreads';
import { useRefDisplay } from './identityDisplay';
import { isProviderWait, ProviderDownStatus } from './ProviderStatus';
import { toolSteps, useSharedActivity } from './liveStatus';
import { formatElapsed } from './runTree';
import { formatClock } from './MessageRow';
import { followUpState, type FollowUp } from './followUps';
import { doingPhrase } from './turnSummary';

/** Run con đang chạy thật (không chờ người/provider): đọc dòng hoạt động để biết việc đang làm. */
function isLive(thread: AgentThreadSummary, child: RunView | undefined): boolean {
  return thread.status === 'working' && !isProviderWait(child)
    && (!child || ['running', 'queued', 'waiting_children'].includes(child.status));
}

export { WorkingDot };

export function WaitClock() {
  return <MorphIcon icon={Clock} size={13} className="flex-none text-[var(--amber)]" />;
}

/**
 * Trạng thái sống của một việc. `variant = 'card'` (hàng trả lời dưới tin giao việc): xong thì "N bước · xong HH:mm";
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
  const duration = formatElapsed(Date.parse(thread.updated_at) - Date.parse(thread.created_at));
  const join = (...parts: string[]) => parts.filter(Boolean).join(' · ');
  let icon: React.ReactNode = null;
  let body: React.ReactNode;
  let tone = 'text-[var(--muted-foreground)]';
  if (thread.status === 'working' && isProviderWait(child)) {
    body = <ProviderDownStatus run={child!} />;
  } else if (thread.status === 'working') {
    const own = thread.child_run_id ? items.filter((item) => item.run_id === thread.child_run_id) : [];
    const running = [...own].reverse().find((item) => item.status === 'running' && item.kind !== 'model_step')
      ?? [...own].reverse().find((item) => item.status === 'running');
    // Việc đang làm bằng lời thường (không phải tên tool + args — mục E).
    const doing = child?.status === 'waiting_children' ? t('activity.childDelegating')
      : running ? doingPhrase(running, t) : '';
    icon = <WorkingDot />;
    body = variant === 'meta' ? join(t('room.working'), stepsLabel, doing) : join(t('room.running'), doing);
  } else if (thread.status === 'waiting_parent') {
    // Spec 055 §5: con đang hỏi cha ("A02 đang hỏi A01").
    icon = <WaitClock />;
    body = t('room.askingParent', { from: refDisplay(thread.to_agent_ref).label, to: refDisplay(thread.from_agent_ref).label });
    tone = 'text-[var(--amber)]';
  } else if (thread.status === 'waiting_human') {
    icon = <WaitClock />;
    body = holderLabel(thread);
    tone = thread.with_ref === viewer ? 'font-medium text-[var(--decide)]' : 'text-[var(--amber)]';
  } else if (thread.status === 'failed') {
    icon = <span aria-hidden="true" className="text-[var(--red)]">✕</span>;
    body = thread.with_state === 'stopped' ? t('room.stopped') : t('room.failed');
    tone = 'text-[var(--red)]';
  } else if (variant === 'meta') {
    icon = <span aria-hidden="true" className="text-[var(--green)]">✓</span>;
    body = join(thread.status === 'partial' ? t('room.partial') : t('room.done'), stepsLabel, duration);
  } else {
    // Mục D: "10 bước · xong 07:33".
    const time = formatClock(thread.updated_at);
    body = join(stepsLabel, thread.status === 'partial' ? t('room.partialAt', { time }) : t('room.doneAt', { time }));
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
    icon = <WorkingDot />;
    body = t('activity.queuedShort');
  } else if (state.kind === 'working') {
    icon = <WorkingDot />;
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
