/**
 * Vết theo thời gian của lượt agent gốc (Spec 062 D19–D20, 10/10/2026; kiểu transcript Claude Code).
 *
 * Mỗi việc của agent gốc là một dòng tại đúng lúc nó xảy ra trong luồng chính; dòng đang chạy nói dạng tiếp diễn
 * ("◌ Đang tra cứu tài liệu …"), xong thì **chính dòng đó** thành kết quả ("✓ Tra cứu tài liệu …") tại chỗ — không dời
 * xuống cuối, không thu gọn. Không có suy nghĩ của model (D20): chỉ việc đã làm và câu tiến độ agent viết.
 *
 * - `TraceLine`: một lời gọi tool / đọc kỹ năng / chạy code của run gốc (dòng hoạt động, Spec 025). Nhãn là
 *   `activity_label` (platform dựng từ tên tool + args, đã bỏ ID máy); không có thì theo loại việc.
 * - `ResultLine`: việc agent gốc giao đã kết thúc ("✓ @A04 xong · <tên bước / tên việc>"), bấm mở luồng của việc.
 * - `RunActivitySource` / `RunPlanSource`: đọc dòng hoạt động / kế hoạch của một run gốc cho dòng thời gian (không vẽ gì).
 */
import React from 'react';
import { useTranslation } from 'react-i18next';
import type { AgentThreadSummary, PlanView, RunActivityItem, RunView } from '../../api/client';
import { useRunActivity } from '../../api/useRunActivity';
import { MorphIcon } from '../common/MorphIcon';
import { Clock } from 'lucide';
import { Spinner } from './InlineAgentThread';
import { Mention } from './Mentions';
import { stripCitations } from './displayText';
import { shortTaskTitle } from './StepCards';
import { actionOf, capitalize } from './turnSummary';
import { finishedActivity, publishActivity } from './liveStatus';
import { runTreeKey, useRunPlan } from './PlanCard';
import { TERMINAL_RUN_STATUSES } from './apiLabels';

type Mark = 'running' | 'done' | 'warning' | 'failed' | 'waiting' | 'idle';

const MARK: Record<Exclude<Mark, 'running' | 'waiting'>, { char: string; className: string }> = {
  done: { char: '✓', className: 'text-[var(--green)]' },
  warning: { char: '⚠', className: 'text-[var(--amber)]' },
  failed: { char: '✕', className: 'text-[var(--red)]' },
  idle: { char: '○', className: 'text-[var(--muted-foreground)]' },
};

/** Dấu đầu dòng vết: vòng quay khi đang chạy, đồng hồ khi chờ duyệt, ✓ / ⚠ / ✕ khi xong. */
export function TraceMark({ mark }: { mark: Mark }) {
  if (mark === 'running') return <Spinner />;
  if (mark === 'waiting') return <MorphIcon icon={Clock} size={13} className="flex-none text-[var(--amber)]" />;
  const glyph = MARK[mark];
  return <span aria-hidden="true" className={`w-3 flex-none text-center leading-none ${glyph.className}`}>{glyph.char}</span>;
}

/** Nhãn đọc được của một việc trong dòng hoạt động ("tra cứu tài liệu …", "đọc kỹ năng …", "chạy code"). */
export function traceLabel(item: RunActivityItem, t: (key: string) => string): string {
  if (item.kind === 'sandbox_exec') return t('trace.code');
  const label = stripCitations(item.activity_label ?? '').trim();
  return label || t(`turn.activity.${actionOf(item) ?? 'tool'}`);
}

const SUFFIX: Partial<Record<RunActivityItem['status'], string>> = {
  warning: 'trace.warning', error: 'trace.error', denied: 'trace.denied', waiting: 'trace.waiting',
};

/** Một việc của agent gốc. `ended`: run gốc đã kết thúc — dòng còn "running" (mất sự kiện xong) không quay mãi. */
export function TraceLine({ item, ended = false }: { item: RunActivityItem; ended?: boolean }) {
  const { t } = useTranslation();
  const label = traceLabel(item, t);
  const running = item.status === 'running' && !ended;
  const mark: Mark = running ? 'running'
    : item.status === 'running' ? 'idle'
    : item.status === 'ok' ? 'done'
    : item.status === 'warning' ? 'warning'
    : item.status === 'waiting' ? 'waiting' : 'failed';
  const suffix = SUFFIX[item.status];
  const text = running ? t('trace.running', { label }) : `${capitalize(label)}${suffix ? ` · ${t(suffix)}` : ''}`;
  return (
    <p data-testid="trace-line" data-status={running ? 'running' : item.status} data-tool={item.tool_id ?? item.kind}
      className="msg-prose flex min-w-0 items-center gap-1.5 text-[length:var(--chat-small)] leading-6 text-[var(--muted-foreground)]">
      <TraceMark mark={mark} />
      <span className="min-w-0 truncate" title={text}>{text}</span>
    </p>
  );
}

/** Việc agent gốc giao đã kết thúc: "✓ @A04 xong · <tên bước>" (bấm mở luồng của việc; brief vẫn chỉ ở luồng, D1). */
export function ResultLine({ thread, onOpen }: { thread: AgentThreadSummary; onOpen?: (thread: AgentThreadSummary) => void }) {
  const { t } = useTranslation();
  const title = thread.plan_step ? stripCitations(thread.plan_step.title) : shortTaskTitle(thread.objective_preview);
  const mark: Mark = thread.status === 'done' ? 'done' : thread.status === 'partial' ? 'warning' : 'failed';
  const state = t(thread.status === 'done' ? 'trace.resultDone' : thread.status === 'partial' ? 'trace.resultPartial'
    : 'trace.resultFailed');
  const body = (
    <>
      <TraceMark mark={mark} />
      <Mention refId={`agent:${thread.to_agent_ref}`} />
      <span className="flex-none">{state}</span>
      {title && <span className="min-w-0 truncate">· {title}</span>}
    </>
  );
  const className = 'msg-prose flex min-w-0 items-center gap-1.5 text-left text-[length:var(--chat-small)] leading-6 text-[var(--muted-foreground)]';
  return onOpen ? (
    <button type="button" data-testid="trace-result" data-status={thread.status} onClick={() => onOpen(thread)}
      className={`${className} rounded-md hover:text-[var(--foreground)]`}>
      {body}
    </button>
  ) : <p data-testid="trace-result" data-status={thread.status} className={className}>{body}</p>;
}

/** Đọc dòng hoạt động của một run gốc (Spec 025) cho vết của lượt; run đã kết thúc đọc một lần mỗi phiên. */
export function RunActivitySource({ run, viewer, onItems }: {
  run: RunView;
  viewer: string;
  onItems: (runId: string, items: RunActivityItem[]) => void;
}) {
  const key = `${viewer}:${run.run_id}`;
  const terminal = TERMINAL_RUN_STATUSES.includes(run.status);
  const [cached] = React.useState(() => (terminal ? finishedActivity.get(key) : undefined));
  const activity = useRunActivity(run.run_id, viewer, !terminal, !cached);
  const items = activity.view?.items ?? cached;
  React.useEffect(() => {
    if (!items) return;
    if (terminal && activity.view) finishedActivity.set(key, items);
    publishActivity(key, items);
    onItems(run.run_id, items);
  }, [items, terminal, activity.view, key, onItems, run.run_id]);
  return null;
}

/** Đọc kế hoạch của một run gốc (các bản và giờ của từng bản, Spec 062 D22) cho dòng thời gian. */
export function RunPlanSource({ run, runs, viewer, onPlan }: {
  run: RunView;
  runs: Record<string, RunView>;
  viewer: string;
  onPlan: (runId: string, plan: PlanView | null) => void;
}) {
  const { plan } = useRunPlan(run, viewer, runTreeKey(run, runs));
  React.useEffect(() => { onPlan(run.run_id, plan); }, [plan, onPlan, run.run_id]);
  return null;
}
