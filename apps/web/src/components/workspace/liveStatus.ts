/**
 * Trạng thái sống của khối hoạt động (Spec 054 §3): dòng thu gọn = mục đang chạy sâu nhất ("Bước 2/4 · A03: gọi
 * export_rows …"), và mỗi agent con đang chạy một dòng "{tên}: {việc đang làm}". Nguồn: dòng hoạt động của cây run
 * (`GET /runs/{id}/activity`, Spec 025) + kế hoạch đã duyệt (Spec 042). Việc đang làm của lời gọi tool là
 * `activity_label` (model viết hoặc platform dựng từ tên tool + args); lượt model đang chạy là "đang suy nghĩ…".
 */
import type { TFunction } from 'i18next';
import type { AgentThreadSummary, PlanView, RunActivityItem, RunView } from '../../api/client';
import { TERMINAL_RUN_STATUSES } from './apiLabels';
import { descendantRuns } from './runTree';

/** Việc của một bước đang chạy: nhãn tool, chạy code, hoặc suy nghĩ. */
export function itemActivity(item: RunActivityItem, t: TFunction): string {
  if (item.kind === 'tool_call') return item.activity_label || t('timeline.actionTool', { tool: item.tool_id ?? '' });
  if (item.kind === 'sandbox_exec') return t('timeline.actionCode');
  return t('timeline.actionThinking');
}

function depthOf(root: RunView, runs: Record<string, RunView>): Map<string, number> {
  const depth = new Map<string, number>([[root.run_id, 0]]);
  for (const item of descendantRuns(root, runs)) depth.set(item.run.run_id, item.depth + 1);
  return depth;
}

/** Bước đang chạy sâu nhất của cây (run con cấp sâu nhất; cùng cấp thì bước bắt đầu sau cùng). */
export function deepestRunning(items: RunActivityItem[], root: RunView, runs: Record<string, RunView>):
  RunActivityItem | undefined {
  const depth = depthOf(root, runs);
  let best: RunActivityItem | undefined;
  for (const item of items) {
    if (item.status !== 'running' || !depth.has(item.run_id)) continue;
    const run = runs[item.run_id];
    if (run && TERMINAL_RUN_STATUSES.includes(run.status)) continue;
    if (!best || depth.get(item.run_id)! > depth.get(best.run_id)!
      || (depth.get(item.run_id) === depth.get(best.run_id) && Date.parse(item.started_at) >= Date.parse(best.started_at))) {
      best = item;
    }
  }
  return best;
}

export interface ChildLine {
  runId: string;
  agentRef: string;
  text: string;
}

/** Mỗi run con đang chạy (mọi cấp) một dòng: việc của bước đang chạy gần nhất, hoặc đang xử lý/đang giao việc. */
export function runningChildLines(items: RunActivityItem[], root: RunView, runs: Record<string, RunView>,
  t: TFunction): ChildLine[] {
  return descendantRuns(root, runs)
    .filter(({ run }) => run.status === 'running' || run.status === 'queued' || run.status === 'waiting_children')
    .map(({ run }) => {
      const own = items.filter((item) => item.run_id === run.run_id);
      const current = [...own].reverse().find((item) => item.status === 'running');
      const text = current ? itemActivity(current, t)
        : run.status === 'waiting_children' ? t('activity.childDelegating') : t('timeline.actionWorking');
      return { runId: run.run_id, agentRef: run.agent_ref, text };
    });
}

/** "Bước n/N" của bước kế hoạch đang làm (bước của việc giao chứa run đang chạy, hoặc bước đang làm đầu tiên). */
export function planStepLabel(plan: PlanView | null, threads: AgentThreadSummary[], runId: string | undefined,
  runs: Record<string, RunView>, t: TFunction): string | null {
  const steps = plan?.approved?.steps;
  if (!steps?.length) return null;
  // Run đang chạy có thể là cháu: leo lên tới run con trực tiếp của run có kế hoạch qua các trao đổi.
  const byChild = new Map(threads.flatMap((thread) => (thread.child_run_id ? [[thread.child_run_id, thread] as const] : [])));
  let cursor = runId;
  const seen = new Set<string>();
  while (cursor && !seen.has(cursor)) {
    seen.add(cursor);
    const thread = byChild.get(cursor);
    if (!thread) break;
    if (thread.plan_step && thread.parent_run_id === plan!.run_id) {
      return t('activity.stepOf', { current: thread.plan_step.number, total: steps.length });
    }
    cursor = thread.parent_run_id ?? undefined;
  }
  const active = steps.find((step) => step.status === 'in_progress');
  return active ? t('activity.stepOf', { current: active.number, total: steps.length }) : null;
}

/** Dòng thu gọn khi cây đang chạy: "[Bước n/N · ]{tên}: {việc}"; null khi chưa biết gì (giữ tiêu đề cũ). */
export function liveStatusLine(items: RunActivityItem[], root: RunView, runs: Record<string, RunView>,
  plan: PlanView | null, threads: AgentThreadSummary[], name: (ref: string) => string, t: TFunction): string | null {
  const item = deepestRunning(items, root, runs);
  if (!item) return null;
  const line = t('activity.childLine', { name: name(item.agent_ref), activity: itemActivity(item, t) });
  const step = planStepLabel(plan, threads, item.run_id, runs, t);
  return step ? `${step} · ${line}` : line;
}
