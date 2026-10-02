import React from 'react';
import { useTranslation } from 'react-i18next';
import type { AgentThreadSummary, RunView, TaskView } from '../../api/client';
import { TASK_STATUS_LABEL } from './apiLabels';
import { useRefDisplay } from './identityDisplay';
import { HandoffCard } from './AgentThreads';
import { MorphIcon } from '../common/MorphIcon';
import { AlertCircle, Check, ChevronDown, ShieldCheck, X } from 'lucide';

/** Toàn bộ run con (mọi cấp) dưới run gốc, kèm độ sâu; chặn vòng lặp child_refs. */
export function descendantRuns(root: RunView, runs: Record<string, RunView>): { run: RunView; depth: number }[] {
  const result: { run: RunView; depth: number }[] = [];
  const walk = (run: RunView, depth: number, seen: Set<string>) => {
    for (const id of run.child_refs) {
      const child = runs[id];
      if (!child || seen.has(id)) continue;
      result.push({ run: child, depth });
      walk(child, depth + 1, new Set(seen).add(id));
    }
  };
  walk(root, 0, new Set([root.run_id]));
  return result;
}

type Tone = 'working' | 'done' | 'waiting' | 'failed' | 'idle';

function toneOf(run: RunView): Tone {
  if (run.status === 'succeeded') return 'done';
  if (run.status === 'failed' || run.status === 'cancelled') return 'failed';
  if (run.status === 'waiting_human') return 'waiting';
  if (run.status === 'running' || run.status === 'waiting_children') return 'working';
  return 'idle';
}

function StatusIcon({ tone, size = 'sm' }: { tone: Tone; size?: 'sm' | 'md' }) {
  const box = size === 'md' ? 'h-4 w-4' : 'h-3.5 w-3.5';
  if (tone === 'working') {
    return <span aria-hidden="true" className={`${box} block flex-none animate-spin rounded-full border-2 border-[var(--blue)] border-t-transparent`} />;
  }
  if (tone === 'done') {
    return (
      <span aria-hidden="true" className={`${box} flex flex-none items-center justify-center rounded-full bg-[var(--blue)] text-white`}>
        <MorphIcon icon={Check} size={size === 'md' ? 10 : 9} />
      </span>
    );
  }
  if (tone === 'waiting') return <MorphIcon icon={AlertCircle} size={size === 'md' ? 16 : 14} className="flex-none text-[var(--amber)]" />;
  if (tone === 'failed') {
    return (
      <span aria-hidden="true" className={`${box} flex flex-none items-center justify-center rounded-full bg-[var(--red)] text-white`}>
        <MorphIcon icon={X} size={9} />
      </span>
    );
  }
  return <span aria-hidden="true" className={`${box} block flex-none rounded-full border border-[var(--border)]`} />;
}

const CLOSED_TASK_STATUSES: TaskView['status'][] = ['completed', 'failed', 'cancelled'];

/**
 * Khối "hoạt động" duy nhất của một yêu cầu: một dòng tóm tắt trạng thái run gốc, mặc định thu gọn; mở ra thì thấy
 * từng run con trực tiếp và `details` (dòng bước, tranh luận, sandbox). Spec 037: mỗi run con là một thẻ giao việc trỏ
 * tới trao đổi giữa agent (việc giao, kết quả của agent con nằm ở đó, không ở hội thoại chính). Spec 040: việc agent
 * con giao tiếp (agent cháu) chỉ hiện trong trao đổi của agent con; trạng thái chờ người và nút mở phiếu duyệt vẫn tính
 * cả cây.
 *
 * Mục cần người dùng hành động không bao giờ bị thu gọn: nút mở phiếu duyệt, việc giao cho người (human task,
 * `source_run_id`, mọi run trong cây) chưa xong, và `actions` (phân xử tranh luận, hủy yêu cầu đang chờ). Trạng thái
 * mở/thu do nơi dùng giữ (`expanded`) để không mất khi khối đổi chỗ trong luồng tin.
 */
export function ActivityBlock({
  rootRun, runs, devUser, onOpenApproval, tasks = [], onOpenTask, threads = [], onOpenThread, expanded, onToggle, details,
  actions,
}: {
  rootRun: RunView;
  runs: Record<string, RunView>;
  /** Danh tính đang xem (nhãn "chờ bạn trả lời"). */
  devUser: string;
  onOpenApproval: (proposalId: string) => void;
  /** Task viewer được xem; lọc theo `source_run_id` thuộc cây run này. */
  tasks?: TaskView[];
  onOpenTask?: (task: TaskView) => void;
  /** Spec 037: trao đổi giữa agent của hội thoại; run con có trao đổi hiện thành thẻ "A giao việc cho B → Xem trao đổi". */
  threads?: AgentThreadSummary[];
  onOpenThread?: (conversationId: string, threadId: string) => void;
  expanded: boolean;
  onToggle: () => void;
  /** Chi tiết kỹ thuật, chỉ hiện khi mở khối. */
  details?: React.ReactNode;
  /** Mục cần người dùng hành động, luôn hiện. */
  actions?: React.ReactNode;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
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
  const humanWait = tree.find((run) => run.status === 'waiting_human');
  const approvalRun = tree.find((run) => run.status === 'waiting_human' && run.wait_reason === 'approval' && run.proposal_id);
  const threadByChildRun = new Map(threads.flatMap((thread) => (thread.child_run_id ? [[thread.child_run_id, thread] as const] : [])));

  const name = agentName(rootRun.agent_ref);
  const progress = total ? t('activity.progress', { done, total }) : '';
  const headerTone: Tone = humanWait ? 'waiting' : toneOf(rootRun);
  const title =
    rootRun.status === 'queued' ? t('activity.queued', { name })
      : rootRun.status === 'succeeded' ? (total ? t('activity.coordinated', { total }) : t('activity.done', { name }))
      : rootRun.status === 'failed' ? t('activity.failed', { progress })
      : rootRun.status === 'cancelled' ? t('activity.cancelled', { progress })
      : humanWait?.wait_reason === 'approval' ? t('activity.waitApproval', { progress })
      : humanWait?.wait_reason === 'input' ? t('activity.waitInput', { name: agentName(humanWait.agent_ref), progress })
      : humanWait?.wait_reason === 'access' ? t('activity.waitAccess', { name: agentName(humanWait.agent_ref), progress })
      : humanWait?.wait_reason === 'paused' ? t('activity.paused', { progress })
      : total ? t('activity.coordinating', { name, total, progress })
      : t('activity.working', { name });

  const taskRow = (task: TaskView) => {
    const tone: Tone = task.status === 'completed' ? 'done'
      : task.status === 'failed' || task.status === 'cancelled' ? 'failed'
      : task.status === 'waiting' ? 'waiting' : 'working';
    return (
      <li key={task.task_id}>
        <button
          type="button"
          onClick={() => onOpenTask?.(task)}
          disabled={!onOpenTask}
          className="flex w-full items-start gap-2 rounded-md px-1.5 py-1 text-left hover:bg-[var(--secondary)] disabled:hover:bg-transparent"
        >
          <span className="mt-[3px] flex flex-none"><StatusIcon tone={tone} /></span>
          <span className="min-w-0 flex-1">
            <span className="flex items-baseline gap-2">
              <span className="flex-none font-medium text-[var(--foreground)]" title={task.assignee_ref}>
                {agentName(task.assignee_ref)}
              </span>
              <span className="truncate text-xs text-[var(--muted-foreground)]">
                {TASK_STATUS_LABEL[task.status]} · {task.objective}
              </span>
            </span>
          </span>
        </button>
      </li>
    );
  };
  const tasksHeading = (
    <li className="px-1.5 pt-1.5 text-xs text-[var(--muted-foreground)]">{t('conversation.humanTasks')}</li>
  );

  return (
    <section aria-label={t('activity.region', { name })} className="text-[13px]">
      <div className="flex items-center gap-2">
        <button
          type="button"
          aria-expanded={expanded}
          onClick={onToggle}
          data-testid="activity-summary"
          className="group flex min-w-0 items-center gap-2 rounded-md py-0.5 text-left text-[var(--muted-foreground)] transition hover:text-[var(--foreground)]"
        >
          <StatusIcon tone={headerTone} size="md" />
          <span className={`min-w-0 truncate ${headerTone === 'waiting' ? 'font-medium text-[var(--foreground)]' : ''}`}>{title}</span>
          <MorphIcon
            icon={ChevronDown}
            size={14}
            className={`flex-none opacity-60 transition-transform group-hover:opacity-100 ${expanded ? '' : '-rotate-90'}`}
          />
        </button>
        {approvalRun && (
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
      {openTasks.length > 0 && (
        <ul className="ml-[7px] mt-1.5 space-y-0.5 border-l border-[var(--border)] pl-4">
          {tasksHeading}
          {openTasks.map(taskRow)}
        </ul>
      )}

      {expanded && (
        <div className="ml-[7px] mt-1.5 space-y-2 border-l border-[var(--border)] pl-4">
          {(children.length > 0 || closedTasks.length > 0) && (
            <ul className="space-y-0.5">
              {children.map(({ run }) => {
                const tone = toneOf(run);
                const thread = threadByChildRun.get(run.run_id);
                // Spec 037: việc của agent con nằm trong trao đổi giữa agent; ở đây chỉ còn thẻ giao việc + trạng thái.
                if (thread && onOpenThread) {
                  return (
                    <li key={run.run_id} className="flex items-start gap-2 px-1.5">
                      <span className="mt-[7px] flex flex-none"><StatusIcon tone={tone} /></span>
                      <span className="min-w-0 flex-1"><HandoffCard thread={thread} viewer={devUser} onOpenThread={onOpenThread} /></span>
                    </li>
                  );
                }
                const summary = run.status === 'waiting_human' && run.wait_reason
                  ? t(`labels.waitReason.${run.wait_reason}`) : t(`labels.runStatus.${run.status}`);
                return (
                  <li key={run.run_id}>
                    <div className="flex items-start gap-2 px-1.5 py-1">
                      <span className="mt-[3px] flex flex-none"><StatusIcon tone={tone} /></span>
                      <span className="min-w-0 flex-1">
                        <span className="flex items-baseline gap-2">
                          <span className="flex-none font-medium text-[var(--foreground)]" title={run.agent_ref}>{agentName(run.agent_ref)}</span>
                          <span className={`truncate text-xs ${tone === 'waiting' ? 'text-[var(--amber)]' : tone === 'failed' ? 'text-[var(--red)]' : 'text-[var(--muted-foreground)]'}`}>
                            {summary}
                          </span>
                        </span>
                      </span>
                    </div>
                  </li>
                );
              })}
              {closedTasks.length > 0 && tasksHeading}
              {closedTasks.map(taskRow)}
            </ul>
          )}
          {details}
        </div>
      )}

      {actions && <div className="mt-2 space-y-2">{actions}</div>}
    </section>
  );
}
