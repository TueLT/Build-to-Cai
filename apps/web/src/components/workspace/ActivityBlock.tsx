import React from 'react';
import { useTranslation } from 'react-i18next';
import type { AgentThreadSummary, Message, RunView, TaskView } from '../../api/client';
import { useRunActivity } from '../../api/useRunActivity';
import { taskStatusLabel } from './apiLabels';
import { useHumanizeRefs, useRefDescription, useRefDisplay } from './identityDisplay';
import { useHolderLabel } from './AgentThreads';
import { MorphIcon } from '../common/MorphIcon';
import { AlertCircle, Check, ChevronDown, Clock, ShieldCheck, X } from 'lucide';
import { isHumanWait, isProviderWait, ProviderDownStatus } from './ProviderStatus';
import { descendantRuns } from './runTree';
import { deepestRunning, finishedActivity, planStepLabel, publishActivity, useSharedActivity } from './liveStatus';
import { Spinner, WaitClock } from './InlineAgentThread';
import { PlanProgress, runTreeKey, useRunPlan } from './PlanCard';
import { inWindow, type ActivitySpan, type ActivityWindow } from './conversationTimeline';
import {
  activityPhrase, capitalize, doingPhrase, doneSummary, formatMinutes, isPlainTally, lowerFirst, tallyActions,
} from './turnSummary';
import { AgentAvatarBox } from './MessageRow';

export { descendantRuns } from './runTree';

/** `answered`: run gốc đã chạy xong — chỉ nói agent đã trả lời, không khẳng định kết quả (câu trả lời có thể là "chưa
 * xác định được"); ✓ xanh (`done`) dành cho việc đã được người xác nhận xong. */
type Tone = 'working' | 'done' | 'answered' | 'waiting' | 'failed' | 'idle' | 'pending';

function StatusIcon({ tone }: { tone: Tone }) {
  const box = 'h-3.5 w-3.5';
  if (tone === 'working') {
    return <span aria-hidden="true" className={`${box} block flex-none animate-spin rounded-full border-2 border-[var(--blue)] border-t-transparent`} />;
  }
  if (tone === 'done') {
    return (
      <span aria-hidden="true" className={`${box} flex flex-none items-center justify-center rounded-full bg-[var(--green)] text-[var(--background)]`}>
        <MorphIcon icon={Check} size={9} />
      </span>
    );
  }
  if (tone === 'waiting') return <MorphIcon icon={AlertCircle} size={14} className="flex-none text-[var(--amber)]" />;
  // Phản hồi #3: việc giao cho người chờ nhận — đồng hồ tĩnh, không vòng quay (vòng quay chỉ khi agent đang làm).
  if (tone === 'pending') return <MorphIcon icon={Clock} size={14} className="flex-none text-[var(--amber)]" />;
  if (tone === 'failed') {
    return (
      <span aria-hidden="true" className={`${box} flex flex-none items-center justify-center rounded-full bg-[var(--red)] text-[var(--background)]`}>
        <MorphIcon icon={X} size={9} />
      </span>
    );
  }
  return <span aria-hidden="true" className={`${box} block flex-none rounded-full border border-[var(--border)]`} />;
}

/** Dấu đầu dòng lượt kiểu Claude Code: vòng quay khi agent đang làm, đồng hồ khi chờ người, ✓ mờ đã trả lời, ✕ lỗi, ○ đoạn
 * trước.
 * Trang trí: trạng thái luôn có bằng chữ trong dòng. */
const GLYPH: Record<Exclude<Tone, 'working' | 'waiting'>, { char: string; className: string }> = {
  done: { char: '✓', className: 'text-[var(--green)]' },
  answered: { char: '✓', className: 'text-[var(--muted-foreground)]' },
  failed: { char: '✕', className: 'text-[var(--red)]' },
  idle: { char: '○', className: 'text-[var(--muted-foreground)]' },
  pending: { char: '○', className: 'text-[var(--muted-foreground)]' },
};

function TurnGlyph({ tone }: { tone: Tone }) {
  if (tone === 'working') return <Spinner />;
  if (tone === 'waiting') return <WaitClock />;
  const glyph = GLYPH[tone];
  return <span aria-hidden="true" className={`w-3 flex-none text-center leading-none ${glyph.className}`}>{glyph.char}</span>;
}

const CLOSED_TASK_STATUSES: TaskView['status'][] = ['completed', 'failed', 'cancelled'];
const WORKING_THREAD_STATUSES = new Set(['working', 'waiting_parent']);

/** Giờ hiện tại, cập nhật mỗi 30 giây khi `active` (thời lượng "2 phút" của lượt đang chạy). */
function useNow(active: boolean): number {
  const [now, setNow] = React.useState(() => Date.now());
  React.useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(timer);
  }, [active]);
  return now;
}

/**
 * Dòng lượt của agent gốc (kiểu Claude Code, phản hồi vòng 2 mục B/C/G). Dòng nói **bằng lời** việc lượt đã làm, dựng từ
 * dòng hoạt động của lượt (không còn "N bước"):
 *
 *   ✓ Chi tiết công việc ›                                    (xong — gắn trên câu trả lời của lượt; câu "Đã giao 1 việc cho
 *                                                              A02 · tra 1 tài liệu · 4 phút" ở tooltip — user yêu cầu 06/10)
 *   ◌ Đang chờ A02 · 2 phút  /  ◌ đang đọc dữ liệu · 1 phút     (đang chạy — ở dải "đang làm" trên khung soạn)
 *
 * - Lượt "trò chuyện" (không dùng tool, không giao việc, không đề xuất/duyệt — vd "@A01 cảm ơn") đã xong: không có dòng
 *   lượt (trả về null), chỉ còn tin của agent.
 * - `strip`: dạng một dòng của dải "đang làm" trên khung soạn ("A01 đang làm cho QX · chờ A02 · 2 phút").
 * - Mặc định thu gọn; bấm mở ra từng câu tiến độ, các bước kế hoạch (Spec 042), việc đã xong giao cho người và `details`
 *   (bước của agent gốc, tranh luận, sandbox).
 *
 * Mục cần người dùng hành động không bao giờ bị thu gọn: nút mở phiếu duyệt, việc giao cho người chưa xong và `actions`
 * (phân xử tranh luận, hủy yêu cầu đang chờ).
 */
export function ActivityBlock({
  rootRun, runs, onOpenApproval, tasks = [], onOpenTask, threads = [], viewer, expanded, onToggle, details,
  actions, current = true, notes = [], window, span, requester, endedAsking, strip, evidence = false,
}: {
  rootRun: RunView;
  runs: Record<string, RunView>;
  onOpenApproval: (proposalId: string) => void;
  /** Task viewer được xem; lọc theo `source_run_id` thuộc cây run này. */
  tasks?: TaskView[];
  onOpenTask?: (task: TaskView) => void;
  /** Spec 037: việc cấp cao nhất (agent gốc giao) của lượt này — "giao N việc cho …", "chờ A02". */
  threads?: AgentThreadSummary[];
  /** Danh tính đang xem (để nói "chờ bạn…"). */
  viewer: string;
  expanded: boolean;
  onToggle: () => void;
  /** Chi tiết kỹ thuật, chỉ hiện khi mở khối. */
  details?: React.ReactNode;
  /** Mục cần người dùng hành động, luôn hiện. */
  actions?: React.ReactNode;
  /** Spec 054 §3c: false = lượt của đoạn đã kết thúc (tạm dừng rồi có chỉ dẫn mới / đã hỏi người). */
  current?: boolean;
  /** Câu tiến độ của agent gốc trong lượt (Spec 054 §3b), cũ → mới: đủ các câu khi mở ra. */
  notes?: Message[];
  /** Khoảng thời gian của lượt: chỉ đếm việc trong khoảng này. */
  window?: ActivityWindow;
  /** Tin đầu … mục mới nhất của lượt: thời lượng ở dòng lượt. */
  span?: ActivitySpan;
  /** Người yêu cầu của lượt: agent hỏi mà không ghi người được hỏi thì là người này. */
  requester?: string;
  /** Đoạn đã kết thúc bằng câu hỏi người này. */
  endedAsking?: string | null;
  /** Dải "đang làm" trên khung soạn: tên agent và người agent đang làm cho (phòng). */
  strip?: { requesterName?: string | null };
  /** Bằng chứng ngoài dòng hoạt động rằng lượt đã làm việc (phiếu duyệt, mục tự duyệt, nguồn của câu trả lời…): không
   * coi là lượt trò chuyện. */
  evidence?: boolean;
}) {
  const { t } = useTranslation();
  const summaryId = React.useId();
  const refDisplay = useRefDisplay();
  const describe = useRefDescription();
  const humanize = useHumanizeRefs();
  const holderLabel = useHolderLabel(viewer);
  const agentName = (ref: string) => refDisplay(ref).label;
  const descendants = descendantRuns(rootRun, runs);
  // Spec 040: hội thoại chính chỉ có việc agent gốc giao trực tiếp; việc agent con giao tiếp nằm trong trao đổi của nó.
  const children = descendants.filter(({ depth }) => depth === 0);
  const treeIds = new Set([rootRun.run_id, ...descendants.map(({ run }) => run.run_id)]);
  const humanTasks = tasks.filter((task) => task.assignee_kind === 'user' && task.source_run_id && treeIds.has(task.source_run_id));
  const openTasks = humanTasks.filter((task) => !CLOSED_TASK_STATUSES.includes(task.status));
  const closedTasks = humanTasks.filter((task) => CLOSED_TASK_STATUSES.includes(task.status));
  const tree = [rootRun, ...descendants.map(({ run }) => run)];
  const humanWait = tree.find(isHumanWait);
  // Spec 051: run chờ provider (không có run chờ người): dòng trạng thái hiện "API status: down" + giờ thử lại.
  const providerWait = humanWait ? undefined : tree.find(isProviderWait);
  const approvalRun = tree.find((run) => run.status === 'waiting_human' && run.wait_reason === 'approval' && run.proposal_id);

  const name = agentName(rootRun.agent_ref);
  const terminal = ['succeeded', 'failed', 'cancelled'].includes(rootRun.status);
  const waitingThread = threads.find((thread) => thread.status === 'waiting_human');
  // Cây đang chạy (không chờ người/provider) → đọc dòng hoạt động (sống) để biết việc đang làm.
  const live = current && !terminal && !humanWait && !providerWait
    && tree.some((run) => ['running', 'queued', 'waiting_children', 'waiting_parent'].includes(run.status));
  // Lượt đã xong (hoặc đoạn đã kết thúc): đọc dòng hoạt động một lần để biết lượt đã làm gì; đã có trong bộ nhớ đệm
  // (dòng lượt khác của cùng run đã đọc) thì không đọc.
  const cacheKey = `${viewer}:${rootRun.run_id}`;
  const shared = useSharedActivity(cacheKey);
  const [missingAtMount] = React.useState(() => shared === undefined);
  const activity = useRunActivity(rootRun.run_id, viewer, live, live || ((terminal || !current) && missingAtMount));
  const fetched = activity.view?.items;
  React.useEffect(() => {
    if (terminal && fetched) finishedActivity.set(cacheKey, fetched);
    // Tin giao việc của lượt lấy "N bước" của agent con từ đây (không tự đọc lại cây).
    if (fetched) publishActivity(cacheKey, fetched);
  }, [terminal, fetched, cacheKey]);
  const items = fetched ?? shared ?? (terminal ? finishedActivity.get(cacheKey) : undefined) ?? [];
  const planRun = live && rootRun.has_plan ? rootRun : undefined;
  const { plan } = useRunPlan(current && rootRun.has_plan ? rootRun : undefined, viewer,
    current && rootRun.has_plan ? runTreeKey(rootRun, runs) : '');
  const now = useNow(current && !terminal);

  const own = items.filter((item) => item.run_id === rootRun.run_id && (!window || inWindow(item.started_at, window)));
  const tally = tallyActions(own);
  // Việc đã giao (assignment) là bằng chứng chắc chắn hơn dòng hoạt động (chưa đọc được thì vẫn nói được "giao việc").
  if (threads.length > tally.delegations) {
    tally.delegations = threads.length;
    tally.delegatedTo = [...new Set([...tally.delegatedTo, ...threads.map((thread) => thread.to_agent_ref)])];
  }
  if (endedAsking) tally.asked = [endedAsking === viewer ? t('turn.you') : agentName(endedAsking)];
  const named = (ref: string) => (tally.asked.includes(ref) ? ref : agentName(ref));
  const plain = isPlainTally(tally) && !evidence && humanTasks.length === 0 && !rootRun.has_sandbox
    && !rootRun.has_plan && !rootRun.has_debate;
  const summary = doneSummary(tally, t, named);
  const elapsed = span ? (current && !terminal ? now : Date.parse(span.to)) - Date.parse(span.from) : NaN;
  const duration = elapsed >= 0 ? formatMinutes(elapsed, t) : '';
  const join = (...parts: (string | null | undefined)[]) => parts.filter(Boolean).join(' · ');

  /** "Đang chờ bạn trả lời" / "Đang chờ <tên> trả lời" (phản hồi #13). */
  const waitingAnswer = (person: string | null | undefined) => (!person || person === viewer
    ? t('activity.waitingYouAnswer') : t('activity.waitingAnswer', { name: agentName(person) }));
  let tone: Tone;
  let body: string;
  // Lượt đã xong / đoạn đã kết thúc: dòng ngắn "Chi tiết công việc", câu tóm tắt đầy đủ ở tooltip.
  let title: string | undefined;
  let working = false;
  if (!current) {
    // Đoạn đã kết thúc (đã hỏi người / có chỉ dẫn mới): lượt trò chuyện thì không có dòng.
    if (plain && !expanded) return null;
    tone = 'idle';
    // Thời lượng chỉ ở tooltip, không trên dòng lượt (user bỏ 07/10).
    body = summary ? t('activity.workDetails') : t('activity.segmentEndedShort');
    if (summary) title = join(summary, duration);
  } else if (humanWait) {
    tone = 'waiting';
    const self = humanWait.agent_ref === rootRun.agent_ref;
    body = join(waitingThread ? holderLabel(waitingThread)
      : humanWait.wait_reason === 'approval' ? t('activity.waitApproval', { progress: '' })
      : humanWait.wait_reason === 'input' ? waitingAnswer(humanWait.wait_addressee ?? requester)
      : humanWait.wait_reason === 'access'
        ? (self ? t('activity.waitAccessShort') : t('activity.waitAccess', { name: agentName(humanWait.agent_ref), progress: '' }))
      : humanWait.wait_reason === 'paused' ? t('activity.paused', { progress: '' })
      : t('activity.workingShort'));
  } else if (rootRun.status === 'queued') {
    tone = 'idle';
    body = t('activity.queuedShort');
  } else if (rootRun.status === 'succeeded') {
    // Mục B: lượt trò chuyện xong → chỉ còn tin của agent.
    if (plain && !expanded) return null;
    tone = 'answered';
    body = summary ? t('activity.workDetails') : t('activity.answered');
    if (summary) title = join(summary, duration);
  } else if (rootRun.status === 'failed' || rootRun.status === 'cancelled') {
    tone = 'failed';
    body = join(capitalize(rootRun.status === 'failed' ? t('room.failed') : t('activity.cancelled', { progress: '' })),
      lowerFirst(summary));
  } else {
    tone = 'working';
    working = true;
    const waitingOn = threads.filter((thread) => WORKING_THREAD_STATUSES.has(thread.status)).map((thread) => thread.to_agent_ref);
    const childAgents = waitingOn.length ? waitingOn
      : rootRun.status === 'waiting_children'
        ? children.filter(({ run }) => !['succeeded', 'failed', 'cancelled'].includes(run.status)).map(({ run }) => run.agent_ref)
        : [];
    const names = [...new Set(childAgents)].map(agentName).join(', ');
    const running = [...own].reverse().find((item) => item.status === 'running' && item.kind !== 'model_step')
      ?? [...own].reverse().find((item) => item.status === 'running');
    const step = planRun ? planStepLabel(plan, threads, deepestRunning(items, rootRun, runs)?.run_id, runs, t) : null;
    const doing = rootRun.status === 'waiting_children' && names
      ? (strip ? t('turn.waitingForShort', { names }) : t('turn.waitingFor', { names }))
      // Dải "đang làm": "<agent> đang làm cho X · đọc dữ liệu" — không thêm "suy nghĩ" (user bỏ 07/10).
      : strip ? doingPhrase(running, t) : t('turn.doing', { activity: activityPhrase(running, t) });
    body = providerWait ? join(step, notes.length ? humanize(notes[notes.length - 1].text ?? '').trim() : '')
      : join(step, strip ? doing : capitalize(doing));
  }

  const lead = strip ? (
    <>
      <AgentAvatarBox agentRef={rootRun.agent_ref} size={20} />
      <span className="flex-none font-semibold text-[var(--foreground)]">{name}</span>
      {working && (
        <span className="flex-none">
          {strip.requesterName ? t('live.workingFor', { name: strip.requesterName }) : t('live.working')}
        </span>
      )}
      {body && <span aria-hidden="true">·</span>}
    </>
  ) : null;

  const taskRow = (task: TaskView) => {
    // Phản hồi #3: người chưa nhận → đồng hồ tĩnh "Đang chờ <tên> nhận"; không có vòng quay cho việc của người.
    const taskTone: Tone = task.status === 'completed' ? 'done'
      : task.status === 'failed' || task.status === 'cancelled' ? 'failed'
      : task.status === 'waiting' ? 'waiting' : task.status === 'open' ? 'pending' : 'idle';
    const state = task.status === 'open' ? t('activity.waitingAccept', { name: agentName(task.assignee_ref) })
      : taskStatusLabel(task.status);
    return (
      <li key={task.task_id}>
        <button
          type="button"
          onClick={() => onOpenTask?.(task)}
          disabled={!onOpenTask}
          className="flex w-full items-start gap-2 rounded-md px-1.5 py-1 text-left hover:bg-[var(--secondary)] disabled:hover:bg-transparent"
        >
          <span className="mt-[3px] flex flex-none"><StatusIcon tone={taskTone} /></span>
          <span className="min-w-0 flex-1">
            <span className="flex items-baseline gap-2">
              {task.status !== 'open' && (
                <span className="flex-none font-medium text-[var(--foreground)]" title={describe(task.assignee_ref) || undefined}>
                  {agentName(task.assignee_ref)}
                </span>
              )}
              <span className="truncate text-[length:var(--chat-small)] text-[var(--muted-foreground)]">
                {state} · {task.objective}
              </span>
            </span>
          </span>
        </button>
      </li>
    );
  };
  const tasksHeading = (
    <li className="px-1.5 pt-1.5 text-[length:var(--chat-meta)] text-[var(--muted-foreground)]">{t('conversation.humanTasks')}</li>
  );

  return (
    <section aria-label={t('activity.region', { name })} className="text-[length:var(--chat-small)]"
      data-testid={strip ? 'live-turn' : 'turn-line'}>
      <div className="-ml-1.5 flex flex-wrap items-center gap-x-2 gap-y-1">
        <button
          type="button"
          aria-expanded={expanded}
          onClick={onToggle}
          data-testid="activity-summary"
          data-tone={tone}
          title={title}
          // Câu tóm tắt cũng là mô tả của nút: screen reader đọc ổn định, không phụ thuộc `title`.
          aria-describedby={title ? summaryId : undefined}
          className="group flex min-w-0 max-w-full items-center gap-1.5 rounded-md px-1.5 py-0.5 text-left text-[var(--muted-foreground)] transition-colors hover:bg-[var(--secondary)]"
        >
          {lead}
          <TurnGlyph tone={tone} />
          <span data-testid="activity-title" className="min-w-0 truncate">
            {body && <span className={tone === 'waiting' && waitingThread?.with_ref === viewer
              ? 'font-medium text-[var(--amber)]' : ''}>{body}</span>}
          </span>
          {current && providerWait && <ProviderDownStatus run={providerWait} className="flex-none" />}
          <MorphIcon
            icon={ChevronDown}
            size={14}
            className={`flex-none opacity-60 transition-transform group-hover:opacity-100 ${expanded ? '' : '-rotate-90'}`}
          />
        </button>
        {title && <span id={summaryId} hidden>{title}</span>}
        {current && approvalRun && (
          <button
            type="button"
            onClick={() => onOpenApproval(approvalRun.proposal_id!)}
            className="btn primary !h-7 flex-none !px-2.5 text-xs inline-flex items-center gap-1"
          >
            <MorphIcon icon={ShieldCheck} size={12} /> {t('activity.openApproval')}
          </button>
        )}
      </div>

      {/* Việc giao cho người chưa xong: cần người hành động nên luôn hiện. */}
      {current && openTasks.length > 0 && (
        <ul className="ml-[7px] mt-1.5 space-y-0.5 border-l border-[var(--border)] pl-4">
          {tasksHeading}
          {openTasks.map(taskRow)}
        </ul>
      )}

      {expanded && (
        <div className="ml-[7px] mt-1 space-y-2.5 border-l border-[var(--border)] pb-1 pl-5">
          {/* Mở bằng bàn phím cũng thấy câu tóm tắt (tooltip chỉ hiện khi rê chuột). */}
          {title && <p data-testid="activity-summary-text" aria-hidden="true" className="text-[var(--muted-foreground)]">{title}</p>}
          {notes.length > 0 && (
            <ol data-testid="activity-notes" aria-label={t('activity.notes', { name })} className="space-y-1">
              {notes.map((note) => (
                <li key={note.message_id} id={`message-${note.message_id}`} data-testid="activity-note"
                  className="flex gap-2 leading-5 text-[var(--muted-foreground)]">
                  <span aria-hidden="true" className="flex-none select-none">⎿</span>
                  <span className="min-w-0 break-words">{humanize(note.text ?? '')}</span>
                </li>
              ))}
            </ol>
          )}
          {plan?.approved && <div data-testid="activity-plan"><PlanProgress plan={plan} /></div>}
          {current && closedTasks.length > 0 && (
            <ul className="space-y-0.5">
              {tasksHeading}
              {closedTasks.map(taskRow)}
            </ul>
          )}
          {details}
        </div>
      )}

      {current && actions && <div className="mt-2 space-y-2">{actions}</div>}
    </section>
  );
}
