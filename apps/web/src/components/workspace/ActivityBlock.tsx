import React from 'react';
import { useTranslation } from 'react-i18next';
import type { AgentThreadSummary, Message, RunActivityItem, RunView, TaskView } from '../../api/client';
import { useRunActivity } from '../../api/useRunActivity';
import { usePlanDraft } from '../../api/usePlanDraft';
import { taskStatusLabel } from './apiLabels';
import { useHumanizeRefs, useRefDescription, useRefDisplay } from './identityDisplay';
import { useHolderLabel } from './AgentThreads';
import { MorphIcon } from '../common/MorphIcon';
import { AlertCircle, Check, Clock, ShieldCheck, X } from 'lucide';
import { isHumanWait, isProviderWait, ProviderDownStatus } from './ProviderStatus';
import { descendantRuns } from './runTree';
import { deepestRunning, finishedActivity, planStepLabel, publishActivity, useSharedActivity } from './liveStatus';
import { Spinner, WaitClock } from './InlineAgentThread';
import { runTreeKey, useRunPlan } from './PlanCard';
import { inWindow, type ActivitySpan, type ActivityWindow } from './conversationTimeline';
import {
  activityPhrase, capitalize, doingPhrase, doneSummary, lowerFirst, tallyActions,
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

/**
 * Dòng lượt của agent gốc (kiểu Claude Code, phản hồi vòng 2 mục B/C/G):
 *
 *   ◌ Đang chờ A02 · 2 phút  /  ◌ Đang xem yêu cầu…  /  ◌ Đang lập kế hoạch… (+ các bước hiện dần)
 *
 * Spec 062 (D19, D21 — 10/10/2026): việc của lượt là các dòng vết theo thời gian trong luồng chính (`TurnTrace`), nên
 * dòng lượt **chỉ còn khi lượt đang chạy/đang chờ** (dòng "đang làm" cuối lượt, hoặc dải trên khung soạn) và khi lượt
 * lỗi/bị hủy; lượt đã xong không có dòng — không còn "Chi tiết công việc" (bỏ khối mở ra: câu tiến độ, bước kế hoạch, việc
 * đã xong giao cho người, chi tiết kỹ thuật). Lượt đã xong mà còn việc giao cho người chưa xong hoặc `actions` thì chỉ còn
 * các mục đó.
 * - `strip`: dạng một dòng của dải "đang làm" ("A01 đang làm cho QX · chờ A02 · 2 phút").
 * - `traced`: dòng nằm trong luồng có vết của lượt — lời gọi tool đang chạy đã có dòng vết riêng, dòng lượt không lặp.
 * - `items`: dòng hoạt động đã đọc sẵn (nguồn của vết); có thì không tự đọc.
 *
 * Mục cần người dùng hành động luôn hiện: nút mở phiếu duyệt, việc giao cho người chưa xong và `actions` (phân xử tranh
 * luận, hủy yêu cầu đang chờ).
 */
export function ActivityBlock({
  rootRun, runs, onOpenApproval, tasks = [], onOpenTask, threads = [], viewer, actions, current = true, notes = [], window,
  requester, endedAsking, strip, traced = false, items: provided,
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
  /** Mục cần người dùng hành động, luôn hiện. */
  actions?: React.ReactNode;
  /** Spec 054 §3c: false = lượt của đoạn đã kết thúc (tạm dừng rồi có chỉ dẫn mới / đã hỏi người). */
  current?: boolean;
  /** Câu tiến độ của agent gốc trong lượt (Spec 054 §3b), cũ → mới: đủ các câu khi mở ra. */
  notes?: Message[];
  /** Khoảng thời gian của lượt: chỉ đếm việc trong khoảng này. */
  window?: ActivityWindow;
  /** Tin đầu … mục mới nhất của lượt (giữ cho nơi gọi; Spec 062 không còn thời lượng ở dòng lượt đã xong). */
  span?: ActivitySpan;
  /** Người yêu cầu của lượt: agent hỏi mà không ghi người được hỏi thì là người này. */
  requester?: string;
  /** Đoạn đã kết thúc bằng câu hỏi người này. */
  endedAsking?: string | null;
  /** Dải "đang làm" trên khung soạn: tên agent và người agent đang làm cho (phòng). */
  strip?: { requesterName?: string | null };
  /** Spec 062 (D19): dòng nằm trong luồng có vết của lượt — không lặp việc đang chạy đã có dòng vết. */
  traced?: boolean;
  /** Dòng hoạt động đã đọc sẵn của cây run (nguồn của vết, Spec 062); có thì không tự đọc. */
  items?: RunActivityItem[];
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
  // Đoạn đã kết thúc không có dòng (Spec 062 D21) nên không đọc.
  const activity = useRunActivity(rootRun.run_id, viewer, live, !provided && current && (live || (terminal && missingAtMount)),
    terminal);
  const fetched = provided ?? activity.view?.items;
  React.useEffect(() => {
    // Dòng hoạt động đọc sẵn (`items`): nơi đọc tự lưu đệm/phát; ở đây chỉ phát bản tự đọc.
    if (provided) return;
    if (terminal && fetched) finishedActivity.set(cacheKey, fetched);
    // Tin giao việc của lượt lấy "N bước" của agent con từ đây (không tự đọc lại cây).
    if (fetched) publishActivity(cacheKey, fetched);
  }, [terminal, fetched, cacheKey, provided]);
  const items = fetched ?? shared ?? (terminal ? finishedActivity.get(cacheKey) : undefined) ?? [];
  const planRun = live && rootRun.has_plan ? rootRun : undefined;
  // Kế hoạch chỉ dùng cho câu tóm tắt của lượt đang chạy ("bước n/N"); thẻ bước dưới tin kế hoạch đã có danh sách bước.
  const { plan } = useRunPlan(current ? planRun : undefined, viewer, current && planRun ? runTreeKey(rootRun, runs) : '');
  // Spec 062 §3: "Đang lập kế hoạch…" + các bước hiện dần (frame tạm) cho tới khi run có kế hoạch thật.
  const draft = usePlanDraft(current && !terminal && !rootRun.has_plan ? rootRun.run_id : null);
  const drafting = !!draft && !rootRun.has_plan;

  const own = items.filter((item) => item.run_id === rootRun.run_id && (!window || inWindow(item.started_at, window)));
  const tally = tallyActions(own);
  // Việc đã giao (assignment) là bằng chứng chắc chắn hơn dòng hoạt động (chưa đọc được thì vẫn nói được "giao việc").
  if (threads.length > tally.delegations) {
    tally.delegations = threads.length;
    tally.delegatedTo = [...new Set([...tally.delegatedTo, ...threads.map((thread) => thread.to_agent_ref)])];
  }
  if (endedAsking) tally.asked = [endedAsking === viewer ? t('turn.you') : agentName(endedAsking)];
  const named = (ref: string) => (tally.asked.includes(ref) ? ref : agentName(ref));
  const summary = doneSummary(tally, t, named);
  const join = (...parts: (string | null | undefined)[]) => parts.filter(Boolean).join(' · ');

  /** "Đang chờ bạn trả lời" / "Đang chờ <tên> trả lời" (phản hồi #13). */
  const waitingAnswer = (person: string | null | undefined) => (!person || person === viewer
    ? t('activity.waitingYouAnswer') : t('activity.waitingAnswer', { name: agentName(person) }));
  let tone: Tone;
  let body: string;
  let working = false;
  // Spec 062 (D21): đoạn đã kết thúc (đã hỏi người / có chỉ dẫn mới) không có dòng — vết của đoạn đã ở luồng chính.
  if (!current) return null;
  if (humanWait) {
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
    // Spec 062 (D21): lượt đã xong không có dòng (không còn "Chi tiết công việc"); chỉ còn mục cần người hành động.
    if (!openTasks.length && !actions) return null;
    tone = 'answered';
    body = '';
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
    const step = planRun ? planStepLabel(plan, threads, deepestRunning(items, rootRun, runs)?.run_id, t) : null;
    const doing = rootRun.status === 'waiting_children' && names
      ? (strip ? t('turn.waitingForShort', { names }) : t('turn.waitingFor', { names }))
      // Spec 062 (D19): trong luồng có vết, tool đang chạy đã có dòng riêng — không lặp.
      : traced ? ''
      // Dải "đang làm": "<agent> đang làm cho X · đọc dữ liệu" — không thêm "suy nghĩ" (user bỏ 07/10).
      : strip ? doingPhrase(running, t) : t('turn.doing', { activity: activityPhrase(running, t) });
    // Spec 062 §3 (D3): run gốc chưa có hoạt động nào ngoài lượt model và chưa giao việc → "Đang xem yêu cầu…"; model
    // bắt đầu gọi `plan_update` → "Đang lập kế hoạch…".
    const idle = rootRun.status === 'running' && !threads.length && !own.some((item) => item.kind !== 'model_step');
    const phase = drafting ? t('stepCards.drafting')
      : idle && !step && (traced || !doingPhrase(running, t)) ? t('stepCards.reviewing') : '';
    body = providerWait ? join(step, notes.length ? humanize(notes[notes.length - 1].text ?? '').trim() : '')
      : phase ? phase : join(step, strip ? doing : capitalize(doing));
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
      {body || lead ? (
        <div className="-ml-1.5 flex flex-wrap items-center gap-x-2 gap-y-1">
          <div data-testid="activity-summary" data-tone={tone}
            className="flex min-w-0 max-w-full items-center gap-1.5 rounded-md px-1.5 py-0.5 text-left text-[var(--muted-foreground)]">
            {lead}
            <TurnGlyph tone={tone} />
            <span data-testid="activity-title" className="min-w-0 truncate">
              {body && <span className={tone === 'waiting' && waitingThread?.with_ref === viewer
                ? 'font-medium text-[var(--amber)]' : ''}>{body}</span>}
            </span>
            {current && providerWait && <ProviderDownStatus run={providerWait} className="flex-none" />}
          </div>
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
      ) : null}

      {/* Spec 062 §3: các bước của kế hoạch đang soạn hiện dần (tạm, thay bằng tin kế hoạch thật khi có). */}
      {drafting && draft && draft.length > 0 && (
        <ol data-testid="plan-drafting" aria-label={t('stepCards.drafting')}
          className="ml-[7px] mt-1 space-y-0.5 border-l border-[var(--border)] pl-4 text-[var(--muted-foreground)]">
          {draft.map((title, index) => (
            <li key={`${index}-${title}`} className="flex gap-1.5">
              <span className="flex-none">{index + 1}.</span>
              <span className="min-w-0 truncate">{title}</span>
            </li>
          ))}
        </ol>
      )}

      {/* Việc giao cho người chưa xong: cần người hành động nên luôn hiện. */}
      {current && openTasks.length > 0 && (
        <ul className="ml-[7px] mt-1.5 space-y-0.5 border-l border-[var(--border)] pl-4">
          {tasksHeading}
          {openTasks.map(taskRow)}
        </ul>
      )}

      {current && actions && <div className="mt-2 space-y-2">{actions}</div>}
    </section>
  );
}
