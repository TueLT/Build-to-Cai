/**
 * Trạng thái sống (Spec 054 §3): dòng tóm tắt lượt của agent gốc chỉ nói về chính nó ("Bước 2/4 · <câu tiến độ mới
 * nhất> · N bước" — U-05, không lặp trạng thái của agent con); Spec 055 §3: mỗi việc giao có dòng phụ sống
 * "⎿ đang chạy · <tool> · N bước" ở dòng việc của nó (`taskLiveStatus`). Nguồn: dòng hoạt động của cây run
 * (`GET /runs/{id}/activity`, Spec 025) + kế hoạch đã duyệt (Spec 042). Việc đang làm của lời gọi tool là
 * `activity_label` (model viết hoặc platform dựng từ loại việc + tên đọc được theo Template; không có tool id/args thô); lượt model đang chạy là "đang suy nghĩ…".
 */
import { useSyncExternalStore } from 'react';
import type { TFunction } from 'i18next';
import type { AgentThreadSummary, PlanView, RunActivityItem, RunView } from '../../api/client';
import { TERMINAL_RUN_STATUSES } from './apiLabels';
import { descendantRuns } from './runTree';
import { actionOf, readableToolLabel } from './turnSummary';

/** Dòng hoạt động của run gốc đã kết thúc (không đổi nữa), theo `viewer:run`: dòng tóm tắt "Xong · N bước" đọc một lần
 * mỗi phiên, không đọc lại mỗi khi mở hội thoại. */
export const finishedActivity = new Map<string, RunActivityItem[]>();

/** Dòng hoạt động mới nhất của mỗi cây run (theo `viewer:run gốc`) mà dòng lượt đã đọc: thẻ việc đã xong lấy "N bước" từ
 * đây thay vì tự đọc lại cây (nhiều thẻ của một lượt không gọi API trùng). */
const latestActivity = new Map<string, RunActivityItem[]>();
const activityListeners = new Set<() => void>();

export function publishActivity(key: string, items: RunActivityItem[]): void {
  if (latestActivity.get(key) === items) return;
  latestActivity.set(key, items);
  activityListeners.forEach((listener) => listener());
}

function subscribeActivity(listener: () => void): () => void {
  activityListeners.add(listener);
  return () => { activityListeners.delete(listener); };
}

/** Dòng hoạt động đã đọc của cây run (`viewer:run gốc`); chưa có → undefined. */
export function useSharedActivity(key: string): RunActivityItem[] | undefined {
  return useSyncExternalStore(subscribeActivity, () => latestActivity.get(key) ?? finishedActivity.get(key));
}

/** Số bước tool (gọi tool, chạy code) của một run trong dòng hoạt động — "N bước" kiểu Claude Code. */
export function toolSteps(items: RunActivityItem[], runId: string): number {
  return items.filter((item) => item.run_id === runId && (item.kind === 'tool_call' || item.kind === 'sandbox_exec')).length;
}

/** Test: mỗi test bắt đầu như lần mở trang đầu tiên (bộ nhớ đệm sống theo module). */
export function clearFinishedActivityCache(): void {
  finishedActivity.clear();
  latestActivity.clear();
}

/** Việc của một bước đang chạy: nhãn tool, chạy code, hoặc suy nghĩ. */
export function itemActivity(item: RunActivityItem, t: TFunction): string {
  // Không hiện tool id thô: nhãn đọc được, không có thì loại việc ("đang đọc dữ liệu").
  if (item.kind === 'tool_call') {
    return readableToolLabel(item) || t('timeline.actionTool', { tool: t(`turn.activity.${actionOf(item) ?? 'tool'}`) });
  }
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


/** Spec 055 §3: trạng thái sống của một việc giao cho dòng phụ "⎿ đang chạy · <tool hiện tại> · N bước": việc của bước
 * đang chạy gần nhất của run con và số bước tool (gọi tool, chạy code) run con đã làm. */
export function taskLiveStatus(items: RunActivityItem[], childRunId: string, t: TFunction):
  { activity: string; steps: number } {
  const own = items.filter((item) => item.run_id === childRunId);
  const current = [...own].reverse().find((item) => item.status === 'running');
  const steps = toolSteps(items, childRunId);
  return { activity: current ? itemActivity(current, t) : t('timeline.actionWorking'), steps };
}
