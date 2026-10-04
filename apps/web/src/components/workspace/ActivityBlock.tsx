import React from 'react';
import { useTranslation } from 'react-i18next';
import type { AgentThreadSummary, Message, RunActivityItem, RunView, TaskView } from '../../api/client';
import { useRunActivity } from '../../api/useRunActivity';
import { TASK_STATUS_LABEL } from './apiLabels';
import { useHumanizeRefs, useRefDescription, useRefDisplay } from './identityDisplay';
import { useHolderLabel } from './AgentThreads';
import { MorphIcon } from '../common/MorphIcon';
import { AlertCircle, Check, ChevronDown, Clock, ShieldCheck, X } from 'lucide';
import { isHumanWait, isProviderWait, ProviderDownStatus } from './ProviderStatus';
import { descendantRuns, formatDuration } from './runTree';
import { deepestRunning, finishedActivity, itemActivity, planStepLabel, publishActivity } from './liveStatus';
import { Spinner, WaitClock } from './InlineAgentThread';
import { PlanProgress, runTreeKey, useRunPlan } from './PlanCard';
import { inWindow, type ActivitySpan, type ActivityWindow } from './conversationTimeline';

export { descendantRuns } from './runTree';

type Tone = 'working' | 'done' | 'waiting' | 'failed' | 'idle' | 'pending';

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

/** Dấu đầu dòng lượt kiểu Claude Code: vòng quay khi agent đang làm, đồng hồ khi chờ người, ✓ xong, ✕ lỗi, ○ đoạn trước.
 * Trang trí: trạng thái luôn có bằng chữ trong dòng. */
const GLYPH: Record<Exclude<Tone, 'working' | 'waiting'>, { char: string; className: string }> = {
  done: { char: '✓', className: 'text-[var(--green)]' },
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

/** Bước của chính agent gốc tính vào "N bước" (như "N tool uses" của Claude Code): gọi tool, chạy code, giao việc. */
const STEP_KINDS = new Set<RunActivityItem['kind']>(['tool_call', 'sandbox_exec', 'delegation']);


const CLOSED_TASK_STATUSES: TaskView['status'][] = ['completed', 'failed', 'cancelled'];

/**
 * Dòng tóm tắt một lượt của agent gốc (Spec 054 §3c: nằm theo dòng thời gian, ngay dưới mục mới nhất của tiến trình;
 * tạm dừng/chỉ dẫn mới tách thành lượt mới). Phản hồi Project Lead (kiểu Claude Code, U-04/U-05): **một dòng mỗi lượt**
 * thay cho từng câu tiến độ + dòng "… đã xử lý xong" riêng:
 *
 *   ● A02 Tình trạng xe · <câu tiến độ mới nhất> · N bước        (đang chạy, sống)
 *   ✓ A02 Tình trạng xe · Xong · N bước · 1m 05s                 (xong)
 *
 * - Dòng chỉ nói về chính agent gốc: câu tiến độ mới nhất của nó (`notes`), không có thì bước của nó đang chạy; khi chỉ
 *   chờ agent con thì "n/N việc xong" — trạng thái của từng con nằm ở dòng "⎿" của dòng việc (U-05: không lặp lại).
 *   Chờ người thì nói chờ ai; chờ provider giữ hiển thị Spec 051.
 * - Mặc định thu gọn; bấm (▸/▾) mở ra từng câu tiến độ, các bước kế hoạch kèm trạng thái (Spec 042), việc đã xong giao
 *   cho người và `details` (bước của agent gốc, tranh luận, sandbox).
 * - `current = false`: lượt của đoạn đã kết thúc (trước chỉ dẫn của người dùng) — dòng tĩnh, không đọc gì.
 *
 * Mục cần người dùng hành động không bao giờ bị thu gọn: nút mở phiếu duyệt, việc giao cho người (human task,
 * `source_run_id`, mọi run trong cây) chưa xong, và `actions` (phân xử tranh luận, hủy yêu cầu đang chờ). Câu hỏi và
 * phiếu duyệt của agent con nằm ở luồng tin chính, không trong khối.
 */
export function ActivityBlock({
  rootRun, runs, onOpenApproval, tasks = [], onOpenTask, threads = [], viewer, expanded, onToggle, details,
  actions, current = true, notes = [], window, span, requester, endedAsking, controls,
}: {
  rootRun: RunView;
  runs: Record<string, RunView>;
  onOpenApproval: (proposalId: string) => void;
  /** Task viewer được xem; lọc theo `source_run_id` thuộc cây run này. */
  tasks?: TaskView[];
  onOpenTask?: (task: TaskView) => void;
  /** Spec 037: trao đổi cấp cao nhất (agent gốc giao) của lượt này — chỉ để đếm "n/N việc xong". */
  threads?: AgentThreadSummary[];
  /** Danh tính đang xem (để nói "chờ bạn…"). */
  viewer: string;
  expanded: boolean;
  onToggle: () => void;
  /** Chi tiết kỹ thuật, chỉ hiện khi mở khối. */
  details?: React.ReactNode;
  /** Mục cần người dùng hành động, luôn hiện. */
  actions?: React.ReactNode;
  /** Spec 054 §3c: false = lượt của đoạn đã kết thúc (tạm dừng rồi có chỉ dẫn mới), chỉ còn tóm tắt tĩnh. */
  current?: boolean;
  /** Câu tiến độ của agent gốc trong lượt (Spec 054 §3b), cũ → mới: câu mới nhất ở dòng, đủ các câu khi mở ra. */
  notes?: Message[];
  /** Khoảng thời gian của lượt: "N bước" chỉ đếm bước trong khoảng này. */
  window?: ActivityWindow;
  /** Tin đầu … mục mới nhất của lượt: thời lượng ở dòng "Xong". */
  span?: ActivitySpan;
  /** Người yêu cầu của lượt: agent hỏi mà không ghi người được hỏi thì là người này. */
  requester?: string;
  /** Đoạn đã kết thúc bằng câu hỏi người này (phản hồi #13: "đã hỏi …" thay "đã làm đến đây"). */
  endedAsking?: string | null;
  /** Điều hướng/Dừng của lượt đang chạy (wireframe: ngay trên dòng lượt). */
  controls?: React.ReactNode;
}) {
  const { t } = useTranslation();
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
  const total = children.length + humanTasks.length;
  const done = children.filter(({ run }) => run.status === 'succeeded').length
    + humanTasks.filter((task) => task.status === 'completed').length;
  const tree = [rootRun, ...descendants.map(({ run }) => run)];
  const humanWait = tree.find(isHumanWait);
  // Spec 051: run chờ provider (không có run chờ người): dòng trạng thái hiện "API status: down" + giờ thử lại.
  const providerWait = humanWait ? undefined : tree.find(isProviderWait);
  const approvalRun = tree.find((run) => run.status === 'waiting_human' && run.wait_reason === 'approval' && run.proposal_id);

  const name = agentName(rootRun.agent_ref);
  const progress = total ? t('activity.progress', { done, total }) : '';
  const terminal = ['succeeded', 'failed', 'cancelled'].includes(rootRun.status);
  const waitingThread = threads.find((thread) => thread.status === 'waiting_human');
  // Spec 054 §3: cây đang chạy (không chờ người/provider) → đọc dòng hoạt động (sống) để biết bước đang chạy, số bước.
  const live = current && !terminal && !humanWait && !providerWait
    && tree.some((run) => ['running', 'queued', 'waiting_children', 'waiting_parent'].includes(run.status));
  // Lượt đã xong: đọc dòng hoạt động một lần (không sống) để có "N bước"; đã có trong bộ nhớ đệm thì không đọc.
  const cacheKey = `${viewer}:${rootRun.run_id}`;
  const [missingAtMount] = React.useState(() => !finishedActivity.has(cacheKey));
  const activity = useRunActivity(rootRun.run_id, viewer, live, live || (current && terminal && missingAtMount));
  const fetched = activity.view?.items;
  React.useEffect(() => {
    if (terminal && fetched) finishedActivity.set(cacheKey, fetched);
    // Thẻ việc của lượt lấy "N bước" của agent con từ đây (không tự đọc lại cây).
    if (fetched) publishActivity(cacheKey, fetched);
  }, [terminal, fetched, cacheKey]);
  const items = fetched ?? (terminal ? finishedActivity.get(cacheKey) : undefined) ?? [];
  const planRun = live && rootRun.has_plan ? rootRun : undefined;
  const { plan } = useRunPlan(current && rootRun.has_plan ? rootRun : undefined, viewer,
    current && rootRun.has_plan ? runTreeKey(rootRun, runs) : '');

  const own = items.filter((item) => item.run_id === rootRun.run_id && (!window || inWindow(item.started_at, window)));
  const steps = own.filter((item) => STEP_KINDS.has(item.kind)).length;
  const stepsLabel = steps ? t('room.steps', { count: steps }) : '';
  const elapsed = span ? Date.parse(span.to) - Date.parse(span.from) : NaN;
  const duration = elapsed > 0 ? formatDuration(elapsed) : '';
  const latestNote = notes.length ? humanize(notes[notes.length - 1].text ?? '').trim() : '';
  const join = (...parts: (string | null | undefined)[]) => parts.filter(Boolean).join(' · ');

  /** "Đang chờ bạn trả lời" / "Đang chờ <tên> trả lời" (phản hồi #13). */
  const waitingAnswer = (person: string | null | undefined) => (!person || person === viewer
    ? t('activity.waitingYouAnswer') : t('activity.waitingAnswer', { name: agentName(person) }));
  let tone: Tone;
  let body: string;
  if (!current) {
    tone = 'idle';
    body = endedAsking
      ? join(endedAsking === viewer ? t('activity.askedYou') : t('activity.asked', { name: agentName(endedAsking) }), stepsLabel)
      : join(t('activity.segmentEndedShort'), stepsLabel);
  } else if (humanWait) {
    tone = 'waiting';
    const self = humanWait.agent_ref === rootRun.agent_ref;
    body = waitingThread ? holderLabel(waitingThread)
      : humanWait.wait_reason === 'approval' ? t('activity.waitApproval', { progress })
      : humanWait.wait_reason === 'input' ? waitingAnswer(humanWait.wait_addressee ?? requester)
      : humanWait.wait_reason === 'access'
        ? (self ? t('activity.waitAccessShort') : t('activity.waitAccess', { name: agentName(humanWait.agent_ref), progress }))
      : humanWait.wait_reason === 'paused' ? t('activity.paused', { progress })
      : t('activity.workingShort');
  } else if (rootRun.status === 'queued') {
    tone = 'idle';
    body = t('activity.queuedShort');
  } else if (rootRun.status === 'succeeded') {
    tone = 'done';
    body = join(t('room.done'), stepsLabel, duration);
  } else if (rootRun.status === 'failed' || rootRun.status === 'cancelled') {
    tone = 'failed';
    body = join(rootRun.status === 'failed' ? t('room.failed') : t('activity.cancelled', { progress: '' }), stepsLabel,
      duration);
  } else {
    tone = 'working';
    const running = [...own].reverse().find((item) => item.status === 'running');
    // Không có gì cụ thể hơn thì dòng lượt chỉ còn "đang làm" (không lặp "đang xử lý…").
    const head = latestNote || (running ? itemActivity(running, t)
      : total ? t('activity.progressShort', { done, total }) : '');
    const step = planRun ? planStepLabel(plan, threads, deepestRunning(items, rootRun, runs)?.run_id, runs, t) : null;
    // Wireframe: "đang làm · 3 bước · đọc quy định nhận ca".
    body = providerWait ? join(step, latestNote) : join(t('room.running'), step, stepsLabel, head);
  }

  const taskRow = (task: TaskView) => {
    // Phản hồi #3: người chưa nhận → đồng hồ tĩnh "Đang chờ <tên> nhận"; không có vòng quay cho việc của người.
    const taskTone: Tone = task.status === 'completed' ? 'done'
      : task.status === 'failed' || task.status === 'cancelled' ? 'failed'
      : task.status === 'waiting' ? 'waiting' : task.status === 'open' ? 'pending' : 'idle';
    const state = task.status === 'open' ? t('activity.waitingAccept', { name: agentName(task.assignee_ref) })
      : TASK_STATUS_LABEL[task.status];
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
    <section aria-label={t('activity.region', { name })} className="text-[length:var(--chat-small)]">
      <div className="-ml-1.5 flex flex-wrap items-center gap-x-2 gap-y-1">
        <button
          type="button"
          aria-expanded={expanded}
          onClick={onToggle}
          data-testid="activity-summary"
          data-tone={tone}
          className="group flex min-w-0 max-w-full items-center gap-1.5 rounded-md px-1.5 py-0.5 text-left text-[var(--muted-foreground)] transition-colors hover:bg-[var(--secondary)]"
        >
          <TurnGlyph tone={tone} />
          {/* Tên agent ở đầu hàng tin (kiểu Slack); dòng lượt chỉ còn trạng thái. */}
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
        {current && controls}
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
