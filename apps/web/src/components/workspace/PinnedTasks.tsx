/**
 * Việc của chính viewer trong hội thoại (Spec 062 §5–6, D12).
 *
 * - `ownTasks`: mỗi request gốc có số `#n` của viewer còn active/queued (và việc vừa xong vài giây) → một thẻ ghim trên
 *   khung soạn: `#n` · tên việc (tiêu đề kế hoạch, chưa có thì dòng đầu tin yêu cầu, ~60 ký tự) · trạng thái (Đang làm
 *   x/y bước · Chờ bạn trả lời · Chờ duyệt · Đang dừng · Tạm dừng · Đang xếp hàng · Xong) · thời lượng. Bấm thẻ → cuộn
 *   tới việc và chèn `#n ` vào khung soạn. Thẻ gộp luôn việc cần làm với việc đó (14/10): nút hành động (Trả lời / Xem &
 *   duyệt / Tiếp tục) và dòng phụ (câu agent hỏi, gợi ý khi tạm dừng) — màn hội thoại dựng qua `extrasOf`.
 * - `routeHashMessage`: "#n <chữ>" của chính requester cho việc còn chạy → câu trả lời (run gốc đang hỏi requester) hoặc
 *   điều hướng; còn lại là tin thường (`hashNote` ghi dòng mờ dưới tin).
 *
 * Chỉ việc của viewer; việc của người khác trong phòng vẫn ở "Việc đang chạy · N" trên thanh phòng.
 */
import React from 'react';
import { useTranslation } from 'react-i18next';
import type { AgentThreadSummary, Message, RequestView, RunView } from '../../api/client';
import { planProgressMeta, runTreeKey, useRunPlan } from './PlanCard';
import { descendantRuns, formatElapsed } from './runTree';
import { previewText } from './displayText';
import { AgentAvatarBox } from './MessageRow';
import { useRefDisplay } from './identityDisplay';
import { TERMINAL_RUN_STATUSES } from './apiLabels';
import { Check, CircleHelp, X } from 'lucide';
import { MorphIcon } from '../common/MorphIcon';

export type TaskState = 'working' | 'asking' | 'approval' | 'pausing' | 'paused' | 'queued' | 'done';

export interface OwnTask {
  number: number;
  request: RequestView;
  root?: RunView;
  /** Tin mở việc (dòng đầu làm tên khi chưa có kế hoạch; đích cuộn tới). */
  opening?: Message;
  state: TaskState;
}

/** Tin "#n <chữ>": số việc và phần chữ; không khớp → null. */
export function parseHashMessage(text: string): { number: number; body: string } | null {
  const match = /^#(\d{1,6})\s+([\s\S]*\S)\s*$/.exec(text.trim());
  return match ? { number: Number(match[1]), body: match[2].trim() } : null;
}

function treeOf(request: RequestView, runs: Record<string, RunView>): RunView[] {
  const root = request.run_id ? runs[request.run_id] : undefined;
  return root ? [root, ...descendantRuns(root, runs).map((item) => item.run)] : [];
}

/** Run gốc đang chờ chính requester trả lời (input/access) — đích của câu trả lời "#n …". */
export function waitingOnRequester(root: RunView | undefined, viewer: string): boolean {
  return !!root && root.status === 'waiting_human' && ['input', 'access'].includes(root.wait_reason ?? '')
    && (!root.wait_addressee || root.wait_addressee === viewer);
}

export function taskState(request: RequestView, runs: Record<string, RunView>, threads: AgentThreadSummary[],
  viewer: string): TaskState {
  if (request.status === 'queued') return 'queued';
  if (request.status !== 'active') return 'done';
  if (request.pause_state) return request.pause_state === 'pausing' ? 'pausing' : 'paused';
  const tree = treeOf(request, runs);
  const asking = tree.some((run) => run.status === 'waiting_human' && ['input', 'access'].includes(run.wait_reason ?? '')
    && (!run.wait_addressee || run.wait_addressee === viewer))
    || threads.some((thread) => thread.request_id === request.request_id && thread.with_state === 'answer'
      && thread.with_ref === viewer);
  if (asking) return 'asking';
  if (tree.some((run) => run.status === 'waiting_human' && run.wait_reason === 'approval')) return 'approval';
  return 'working';
}

/** Việc có số của viewer: active/queued, cùng việc vừa xong (`recent`), theo số việc. Việc hỏi tiếp của agent con không
 * có số nên không có thẻ; request đã gửi vào việc khác (`joined`) cũng không. */
export function ownTasks(requests: RequestView[], runs: Record<string, RunView>, threads: AgentThreadSummary[],
  history: Message[], viewer: string, recent: ReadonlySet<string> = new Set()): OwnTask[] {
  // Request đã chuyển vào việc #n khác (`task_join`, dòng "→ Đã gửi vào #n …") không có việc riêng: không có thẻ (F3, 12/10).
  const joined = new Set(history.flatMap((message) => message.kind === 'joined' && message.run_id ? [message.run_id] : []));
  return requests
    .filter((request) => request.requester_id === viewer && request.task_number != null
      && !(request.run_id && joined.has(request.run_id))
      && (['active', 'queued'].includes(request.status) || recent.has(request.request_id)))
    .sort((a, b) => (a.task_number ?? 0) - (b.task_number ?? 0))
    .map((request) => ({
      number: request.task_number!,
      request,
      root: request.run_id ? runs[request.run_id] : undefined,
      opening: history.filter((message) => message.request_id === request.request_id && message.author_ref === viewer)
        .sort((a, b) => a.sequence - b.sequence)[0],
      state: taskState(request, runs, threads, viewer),
    }));
}

/** Dòng mờ dưới tin "#n …" đã gửi như tin thường (việc không thuộc người gửi hoặc không còn chạy); null = không có. */
export function hashNote(message: Message, requests: RequestView[]): { key: 'notYours' | 'notRunning'; number: number } | null {
  if ((message.kind ?? 'message') !== 'message') return null;
  const parsed = parseHashMessage(message.text ?? '');
  if (!parsed) return null;
  const target = requests.find((request) => request.task_number === parsed.number);
  if (!target) return { key: 'notRunning', number: parsed.number };
  if (target.requester_id !== message.author_ref) return { key: 'notYours', number: parsed.number };
  if (target.request_id === message.request_id) return null;  // chính tin mở việc #n
  return { key: 'notRunning', number: parsed.number };
}

/** Dòng đầu tin mở việc, bỏ các @nhắc ở đầu (tên việc dự phòng khi chưa có kế hoạch). */
function openingLine(task: OwnTask): string {
  return (task.opening?.text ?? '').replace(/^(?:\s*@\S+)+\s*/, '').split('\n')[0];
}

function useNow(active: boolean): number {
  const [now, setNow] = React.useState(() => Date.now());
  React.useEffect(() => {
    if (!active) return;
    // Mỗi giây: thời lượng hiện tới giây, nhịp 30 s làm thẻ đứng ở "0 giây" nửa phút đầu (persona test 18/10).
    const timer = setInterval(() => setNow(Date.now()), 1_000);
    return () => clearInterval(timer);
  }, [active]);
  return now;
}

const TONE: Record<TaskState, string> = {
  working: 'text-[var(--muted-foreground)]',
  asking: 'font-semibold text-[var(--decide)]',
  approval: 'font-semibold text-[var(--decide)]',
  pausing: 'text-[var(--muted-foreground)]',
  paused: 'text-[var(--muted-foreground)]',
  queued: 'text-[var(--muted-foreground)]',
  done: 'text-[var(--green)]',
};

/** Việc cần người dùng làm với một thẻ: nút hành động và dòng phụ dưới thẻ. */
export interface TaskCardAction {
  label: string;
  onClick: () => void;
  /** Đang ở chế độ trả lời việc này: nút là "Đang trả lời ✕" (bấm để thoát). */
  pressed?: boolean;
  disabled?: boolean;
}

export interface TaskCardExtras {
  /** Dòng phụ dưới thẻ: câu agent hỏi, gợi ý nhập chỉ dẫn khi tạm dừng. */
  detail?: string;
  /** Chữ đầy đủ của dòng phụ cho tooltip khi `detail` là bản xem trước (Spec 097); không có = `detail`. */
  detailTitle?: string;
  action?: TaskCardAction;
}

function PinnedTaskCard({ task, runs, viewer, onSelect, extras }: {
  task: OwnTask;
  runs: Record<string, RunView>;
  viewer: string;
  onSelect: (task: OwnTask) => void;
  extras?: TaskCardExtras;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const root = task.root;
  const { plan } = useRunPlan(root?.has_plan ? root : undefined, viewer, root ? runTreeKey(root, runs) : '');
  const version = plan?.approved ?? plan?.pending;
  // Spec 097: tên việc là chữ thường một dòng (tiêu đề kế hoạch hoặc dòng đầu tin yêu cầu), không còn markdown.
  const title = previewText(version?.title)
    || previewText(openingLine(task))
    || t('taskCards.untitled', { name: refDisplay(task.request.target_agent_id).label });
  const short = previewText(title, 59);
  const progress = plan ? planProgressMeta(plan) : null;
  const status = task.state === 'working' && progress
    ? t('taskCards.status.progress', progress) : t(`taskCards.status.${task.state}`);
  const running = !!root && !TERMINAL_RUN_STATUSES.includes(root.status);
  const now = useNow(running);
  const started = task.opening ? Date.parse(task.opening.created_at) : NaN;
  // Run gốc đã kết thúc: không có mốc kết thúc nên không hiện thời lượng (trước đây luôn là "0 giây").
  const duration = running && !Number.isNaN(started) ? formatElapsed(now - started) : '';
  const needsYou = task.state === 'asking' || task.state === 'approval';
  const action = extras?.action;
  return (
    <div data-testid="pinned-task" data-state={task.state} data-number={task.number}
      className={`flex w-full min-w-0 flex-col rounded-lg border text-[length:var(--chat-small)] ${
        needsYou ? 'border-[var(--decide-border)] bg-[var(--decide-soft)]' : 'border-[var(--border)] bg-[var(--card)]'}`}>
      {/* Thẻ rộng bằng khung soạn: tên việc co theo chỗ trống, trạng thái · thời lượng · nút luôn ở mép phải. */}
      <div className="flex min-w-0 items-center gap-1 pr-1">
        <button type="button" title={t('taskCards.insertHint', { number: task.number })}
          aria-label={t('taskCards.cardLabel', { number: task.number, title: short, status })}
          onClick={() => onSelect(task)}
          className="flex min-w-0 flex-1 items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-left hover:bg-[var(--secondary)]">
          <span className="flex-none font-semibold text-[var(--foreground)]">#{task.number}</span>
          <AgentAvatarBox agentRef={task.request.target_agent_id} size={16} />
          <span className="min-w-0 flex-1 truncate text-[var(--foreground)]">{title}</span>
          <span aria-hidden="true" className="text-[var(--muted-foreground)]">·</span>
          {/* Hẹp (điện thoại, tiếng Anh): tên việc co hết rồi trạng thái mới co, không tràn xuống dưới nút việc. */}
          <span data-testid="pinned-task-status" className={`flex min-w-0 items-center gap-1 ${TONE[task.state]}`}>
            {task.state === 'asking' && <MorphIcon icon={CircleHelp} size={12} className="flex-none" />}
            {task.state === 'done' && <MorphIcon icon={Check} size={12} className="flex-none" />}
            <span className="truncate">{status}</span>
          </span>
          {duration && task.state !== 'queued' && (
            <span className="flex-none text-[var(--muted-foreground)]">· {duration}</span>
          )}
        </button>
        {/* Việc cần bạn làm với việc này, ngay trên thẻ (Trả lời / Xem & duyệt / Tiếp tục). */}
        {action && (
          <button type="button" data-testid="pinned-task-action" onClick={action.onClick} disabled={action.disabled}
            aria-pressed={action.pressed ?? undefined}
            className={`flex h-6 flex-none items-center gap-1 rounded-md px-2 text-xs font-semibold disabled:cursor-not-allowed disabled:opacity-50 ${
              action.pressed
                ? 'border border-[var(--decide)] text-[var(--decide)] hover:bg-[var(--card)]'
                : `bg-[var(--foreground)] text-[var(--background)] hover:opacity-85 ${needsYou ? 'needs-you-action' : ''}`}`}>
            {action.label}
            {action.pressed && <MorphIcon icon={X} size={12} />}
          </button>
        )}
      </div>
      {extras?.detail && (
        <p data-testid="pinned-task-detail" title={extras.detailTitle ?? extras.detail}
          className="truncate px-2.5 pb-1.5 text-[var(--muted-foreground)]">{extras.detail}</p>
      )}
    </div>
  );
}

export function PinnedTaskCards({ tasks, runs, viewer, onSelect, extrasOf }: {
  tasks: OwnTask[];
  runs: Record<string, RunView>;
  viewer: string;
  onSelect: (task: OwnTask) => void;
  /** Nút hành động và dòng phụ của từng thẻ (màn hội thoại biết trả lời/duyệt/tiếp tục vào đâu). */
  extrasOf?: (task: OwnTask) => TaskCardExtras | undefined;
}) {
  const { t } = useTranslation();
  if (!tasks.length) return null;
  return (
    <section aria-label={t('taskCards.region')} data-testid="pinned-tasks" className="chat-column flex flex-col gap-1.5 px-5 pb-1.5">
      {tasks.map((task) => (
        <PinnedTaskCard key={task.request.request_id} task={task} runs={runs} viewer={viewer} onSelect={onSelect}
          extras={extrasOf?.(task)} />
      ))}
    </section>
  );
}

/** Menu "#" (gõ # ở đầu khung soạn): việc đang chạy của mình, bấm để chèn "#n ". */
export function HashTaskMenu({ tasks, onPick }: { tasks: OwnTask[]; onPick: (task: OwnTask) => void }) {
  const { t } = useTranslation();
  if (!tasks.length) return null;
  return (
    <div role="listbox" aria-label={t('taskCards.menu')} data-testid="hash-task-menu"
      className="absolute bottom-full left-0 z-20 mb-1 w-72 overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--card)] p-1 shadow-lg">
      {tasks.map((task) => (
        <button key={task.request.request_id} type="button" role="option" aria-selected={false}
          onMouseDown={(event) => event.preventDefault()} onClick={() => onPick(task)}
          className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm hover:bg-[var(--secondary)]">
          <span className="font-semibold">#{task.number}</span>
          <span className="min-w-0 flex-1 truncate text-[var(--muted-foreground)]">{previewText(openingLine(task))}</span>
          <span className={`flex-none text-xs ${TONE[task.state]}`}>{t(`taskCards.status.${task.state}`)}</span>
        </button>
      ))}
    </div>
  );
}
