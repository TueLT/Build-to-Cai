/**
 * Việc agent giao ở luồng chính (Spec 055 §3; phòng kiểu Slack — phản hồi vòng 2 của Project Lead, mục D/F).
 *
 * Mục D — giao việc là **một tin thường** của agent giao (không còn thẻ có viền), dưới nó là một hàng trả lời kiểu Slack:
 *
 *   [A1] A01 Quản lý đội xe · 07:30
 *        @A02 Tình trạng xe  Đánh giá tình trạng xe ca sáng KV01…   (brief tối đa 2 dòng, "Xem thêm")
 *        [A2] 10 bước · xong 07:33 · Xem luồng                       (xong)
 *        [A2] ◌ đang làm · đọc dữ liệu · Xem luồng                    (đang chạy — vòng quay chỉ khi agent đang làm)
 *        [A2] ◷ Đang chờ bạn trả lời · Xem luồng                      (chờ người — đồng hồ tĩnh)
 *        [A2] ✕ đã dừng · Xem luồng                                   (dừng / lỗi)
 *        ↳ 1 trao đổi tiếp · ✓ trả lời cuối 07:40
 *
 * Mục F — khi việc của con kết thúc, luồng chính có **một dòng sự kiện** tại đúng lúc đó (13px, mờ; chỉ avatar mang màu
 * agent): "[A2] A02 → A01 · Báo cáo xong: <câu đầu của kết quả> · 07:33 · Xem luồng".
 *
 * Bấm "Xem luồng" mở khung luồng bên phải (brief, các bước "⎿", điều hướng, kết quả của con).
 */
import React from 'react';
import { useTranslation } from 'react-i18next';
import { Clock } from 'lucide';
import type { AgentThreadSummary, RunView } from '../../api/client';
import { useRunActivity } from '../../api/useRunActivity';
import { MorphIcon } from '../common/MorphIcon';
import { useHolderLabel } from './AgentThreads';
import { useHumanizeRefs, useRefDisplay } from './identityDisplay';
import { isProviderWait, ProviderDownStatus } from './ProviderStatus';
import { Mention } from './Mentions';
import { toolSteps, useSharedActivity } from './liveStatus';
import { formatDuration } from './runTree';
import { ContinuesPreviousWork } from './ParentDialogue';
import { AgentAvatarBox, formatClock } from './MessageRow';
import { followUpState, type FollowUp } from './followUps';
import type { ChildEvent } from './conversationTimeline';
import { activityPhrase, firstSentence } from './turnSummary';

/** Run con đang chạy thật (không chờ người/provider): đọc dòng hoạt động để biết việc đang làm. */
function isLive(thread: AgentThreadSummary, child: RunView | undefined): boolean {
  return thread.status === 'working' && !isProviderWait(child)
    && (!child || ['running', 'queued', 'waiting_children'].includes(child.status));
}

export function Spinner() {
  return <span aria-hidden="true" className="spin" />;
}

export function WaitClock() {
  return <MorphIcon icon={Clock} size={13} className="flex-none text-[var(--muted-foreground)]" />;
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
  const duration = formatDuration(Date.parse(thread.updated_at) - Date.parse(thread.created_at));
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
      : running ? activityPhrase(running, t) : '';
    icon = <Spinner />;
    body = variant === 'meta' ? join(t('room.working'), stepsLabel, doing) : join(t('room.running'), doing);
  } else if (thread.status === 'waiting_parent') {
    // Spec 055 §5: con đang hỏi cha ("A02 đang hỏi A01").
    icon = <WaitClock />;
    body = t('room.askingParent', { from: refDisplay(thread.to_agent_ref).label, to: refDisplay(thread.from_agent_ref).label });
    tone = 'text-[var(--muted-foreground)]';
  } else if (thread.status === 'waiting_human') {
    icon = <WaitClock />;
    body = holderLabel(thread);
    tone = thread.with_ref === viewer ? 'font-medium text-[var(--foreground)]' : 'text-[var(--muted-foreground)]';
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
    icon = <Spinner />;
    body = t('activity.queuedShort');
  } else if (state.kind === 'working') {
    icon = <Spinner />;
    body = t('room.running');
  } else if (state.kind === 'waiting') {
    icon = <WaitClock />;
    tone = 'text-[var(--muted-foreground)]';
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

/** Brief dài hơn mức này (hoặc nhiều dòng) thì kẹp 2 dòng, có "Xem thêm". */
const BRIEF_CLAMP = 160;

/**
 * Mục D: tin giao việc của agent (nội dung của hàng tin — đầu hàng avatar · tên · giờ do `MessageRow` vẽ). `active`:
 * luồng đang mở bên phải. `followUps`: các lượt nhắn tiếp trong luồng — "↳ N trao đổi tiếp" + trạng thái lượt mới nhất.
 */
export function DelegationMessage({ thread, text, runs, viewer, active = false, followUps = [], onOpen }: {
  thread: AgentThreadSummary;
  /** Chữ của tin giao việc; hội thoại cũ không có tin thì theo brief của assignment. */
  text?: string | null;
  runs: Record<string, RunView>;
  viewer: string;
  active?: boolean;
  followUps?: FollowUp[];
  onOpen: (thread: AgentThreadSummary) => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const humanize = useHumanizeRefs();
  const [open, setOpen] = React.useState(false);
  const names = { from: refDisplay(thread.from_agent_ref).label, to: refDisplay(thread.to_agent_ref).label };
  const brief = humanize((text ?? '').trim() || thread.objective_preview);
  const long = brief.length > BRIEF_CLAMP || brief.includes('\n');
  return (
    <section aria-label={t('room.taskRegion', names)} data-testid="task-line" data-thread={thread.thread_id}
      className="msg-prose">
      <p data-testid="task-head" className={`whitespace-pre-wrap break-words text-[length:var(--chat-body)] leading-6 text-[var(--foreground)] ${
        long && !open ? 'line-clamp-2' : ''}`}>
        <Mention refId={`agent:${thread.to_agent_ref}`} />{' '}{brief}
      </p>
      <span className="flex flex-wrap items-center gap-x-2">
        {long && (
          <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} data-testid="task-brief-toggle"
            className="text-[length:var(--chat-small)] font-medium text-[var(--blue)] hover:underline">
            {open ? t('room.less') : t('room.more')}
          </button>
        )}
        <ContinuesPreviousWork thread={thread} />
      </span>
      <button type="button" className="thread-reply" onClick={() => onOpen(thread)} aria-pressed={active}
        data-testid="task-reply" title={t('room.openThreadOf', names)}>
        <span className="flex min-w-0 max-w-full items-center gap-1.5">
          <AgentAvatarBox agentRef={thread.to_agent_ref} size={20} />
          <TaskStatus thread={thread} runs={runs} viewer={viewer} />
          <span aria-hidden="true" className="text-[var(--muted-foreground)]">·</span>
          <span className="flex-none font-semibold text-[var(--blue)]">{t('room.viewThread')}</span>
        </span>
        {/* Lượt nhắn tiếp trong luồng: cùng hàng trả lời. */}
        {followUps.length > 0 && (
          <span data-testid="task-followups" className="flex min-w-0 max-w-full items-center gap-2 pl-1 text-[var(--muted-foreground)]">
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

/** Mục F: dòng sự kiện một dòng ở luồng chính khi việc của agent con kết thúc hoặc cần một người. */
export function ChildEventLine({ thread, event, time, onOpen }: {
  thread: AgentThreadSummary;
  event: ChildEvent;
  time: string;
  onOpen: (thread: AgentThreadSummary) => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const humanize = useHumanizeRefs();
  const from = refDisplay(thread.to_agent_ref).label;
  const to = refDisplay(thread.from_agent_ref).label;
  const sentence = firstSentence(humanize(event.text ?? ''));
  const what = event.kind === 'reported' ? (sentence ? t('childEvent.reportedText', { text: sentence }) : t('childEvent.reported'))
    : event.kind === 'failed' ? (sentence ? t('childEvent.failedText', { text: sentence }) : t('childEvent.failed'))
    : event.kind === 'stopped' ? t('childEvent.stopped')
    : event.need === 'approval' ? t('childEvent.needApproval') : t('childEvent.needAnswer');
  const clock = formatClock(time);
  return (
    <div data-testid="child-event" data-kind={event.kind} data-thread={thread.thread_id}
      className="child-event" role="note" aria-label={t('childEvent.region', { from })}>
      <AgentAvatarBox agentRef={thread.to_agent_ref} size={18} />
      <span className="min-w-0 truncate">
        <span className="font-medium">{from}</span>
        {' → '}
        {event.kind === 'asks' && event.person ? <Mention refId={`user:${event.person}`} /> : <span>{to}</span>}
        {' · '}
        <span className={event.kind === 'failed' || event.kind === 'stopped' ? 'text-[var(--red)]' : ''}>{what}</span>
      </span>
      {clock && <time className="flex-none" dateTime={time}>{clock}</time>}
      <button type="button" className="flex-none font-semibold text-[var(--blue)] hover:underline" onClick={() => onOpen(thread)}>
        {t('room.viewThread')}
      </button>
    </div>
  );
}
