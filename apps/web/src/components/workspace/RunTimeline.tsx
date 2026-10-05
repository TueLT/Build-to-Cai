import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import {
  getRunSandboxExecutions, type AgentThreadSummary, type RunActivityItem, type RunView, type SandboxExecutionView,
} from '../../api/client';
import { reasoningKey, useRunActivity, type ReasoningDrafts } from '../../api/useRunActivity';
import { TERMINAL_RUN_STATUSES } from './apiLabels';
import { useRefDisplay } from './identityDisplay';
import { MorphIcon } from '../common/MorphIcon';
import { ChevronDown, ChevronRight } from 'lucide';
import { isHumanWait, isProviderWait, ProviderDownStatus } from './ProviderStatus';
import { inWindow, type ActivityWindow } from './conversationTimeline';
import { descendantRuns } from './runTree';

/** Một dòng trong cây: bước của run; việc giao cho agent con mang các bước của run con. */
export interface TimelineNode {
  item: RunActivityItem;
  children: TimelineNode[];
}

/** Cây bước dưới `rootRunId`: bước của mỗi run theo thứ tự, run con treo dưới dòng giao việc; chặn vòng lặp. */
export function buildTimeline(items: RunActivityItem[], rootRunId: string): TimelineNode[] {
  const byRun = new Map<string, RunActivityItem[]>();
  for (const item of items) byRun.set(item.run_id, [...(byRun.get(item.run_id) ?? []), item]);
  const build = (runId: string, seen: Set<string>): TimelineNode[] => (byRun.get(runId) ?? []).map((item) => ({
    item,
    children: item.kind === 'delegation' && item.child_run_id && !seen.has(item.child_run_id)
      ? build(item.child_run_id, new Set(seen).add(item.child_run_id)) : [],
  }));
  return build(rootRunId, new Set([rootRunId]));
}

const pad = (value: number) => String(value).padStart(2, '0');
/** mm:ss (hoặc h:mm:ss) của một khoảng ms. */
export function formatElapsed(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  return hours ? `${hours}:${pad(minutes)}:${pad(total % 60)}` : `${pad(minutes)}:${pad(total % 60)}`;
}

/** Số token gọn cho dòng thu gọn: 950, 12k, 1.2M. */
export function formatTokens(value: number): string {
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1).replace(/\.0$/, '')}M`;
  if (value >= 1_000) return `${Math.round(value / 1_000)}k`;
  return String(value);
}

type RunPartial = NonNullable<RunView['partial']>;

/** Nhãn kết quả một phần (Spec 036): lý do dừng sớm (ngân sách bước/token/thời gian, lặp lỗi tool, output sai). */
export function partialLabel(partial: RunPartial, t: TFunction): string {
  const key = partial.reason === 'budget_exhausted' && partial.budget ? partial.budget : partial.reason;
  const label = t(`timeline.partial.${key}`);
  return partial.finished_by === 'platform' ? `${label} ${t('timeline.partialPlatform')}` : label;
}

function PartialBadge({ partial, testId }: { partial: RunPartial; testId: string }) {
  const { t } = useTranslation();
  return (
    <span data-testid={testId} className="inline-flex max-w-full items-center rounded-full border border-[var(--amber)] px-2 py-0.5 text-[11px] text-[var(--amber)]">
      {partialLabel(partial, t)}
    </span>
  );
}

function formatSeconds(ms: number, language: string): string {
  return (ms / 1000).toLocaleString(language, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
}

/** Việc agent đang làm (một dòng thu gọn): bước đang chạy gần nhất, chờ người, hoặc đang chờ run con. `treeRunIds`: mọi
 * run của cây (không chỉ run có bước trong `items`: `ownStepsOnly` lọc bỏ bước của run con, nhưng run con đang chờ người
 * vẫn phải được nói là "chờ", không phải "đang giao việc"). */
export function currentAction(items: RunActivityItem[], treeRunIds: ReadonlySet<string>, runs: Record<string, RunView>,
  name: (ref: string) => string, t: TFunction): { agentRef: string | null; text: string } {
  const inTree = (run: RunView) => treeRunIds.has(run.run_id);
  const waiting = Object.values(runs).find((run) => isHumanWait(run) && inTree(run));
  if (waiting) return { agentRef: waiting.agent_ref, text: t('timeline.actionWaiting') };
  // Spec 051: run chờ provider — chuỗi cố định "API status: down" (giờ thử lại hiện riêng dưới dòng tóm tắt).
  const provider = Object.values(runs).find((run) => isProviderWait(run) && inTree(run));
  if (provider) return { agentRef: provider.agent_ref, text: t('activity.providerDown') };
  const running = [...items].reverse().find((item) => item.status === 'running');
  if (running) {
    const text = running.kind === 'tool_call' ? t('timeline.actionTool', { tool: running.tool_id ?? '' })
      : running.kind === 'sandbox_exec' ? t('timeline.actionCode') : t('timeline.actionThinking');
    return { agentRef: running.agent_ref, text };
  }
  const open = items.filter((item) => item.kind === 'delegation' && item.child_run_id
    && !TERMINAL_RUN_STATUSES.includes(runs[item.child_run_id]?.status ?? 'running'));
  if (open.length) {
    const parent = open[open.length - 1].agent_ref;
    const names = [...new Set(open.filter((item) => item.agent_ref === parent)
      .map((item) => name(item.target_agent_ref ?? '')))].join(', ');
    return { agentRef: parent, text: t('timeline.actionDelegating', { names }) };
  }
  return { agentRef: items.length ? items[items.length - 1].agent_ref : null, text: t('timeline.actionWorking') };
}

function StatusMark({ status }: { status: RunActivityItem['status'] }) {
  const { t } = useTranslation();
  const label = t(`timeline.status.${status}`);
  if (status === 'running') {
    return <span role="img" aria-label={label} className="block h-3 w-3 flex-none animate-spin rounded-full border-2 border-[var(--blue)] border-t-transparent" />;
  }
  const symbol = { ok: '✓', warning: '⚠', error: '✗', denied: '⊘', waiting: '…' }[status];
  const tone = { ok: 'text-[var(--blue)]', warning: 'text-[var(--amber)]', error: 'text-[var(--red)]',
    denied: 'text-[var(--red)]', waiting: 'text-[var(--amber)]' }[status];
  return <span role="img" aria-label={label} className={`w-3 flex-none text-center text-xs font-bold ${tone}`}>{symbol}</span>;
}

function SandboxCallDetail({ item, devUser }: { item: RunActivityItem; devUser: string }) {
  const { t } = useTranslation();
  const [call, setCall] = useState<SandboxExecutionView | null | undefined>(undefined);
  useEffect(() => {
    const controller = new AbortController();
    getRunSandboxExecutions(item.run_id, { devUser, signal: controller.signal })
      .then((view) => setCall(view.items.find((entry) => entry.call_id === item.call_id) ?? null))
      .catch(() => { if (!controller.signal.aborted) setCall(null); });
    return () => controller.abort();
  }, [item.run_id, item.call_id, devUser]);
  if (call === undefined) return <p className="text-[11px] text-[var(--muted-foreground)]">{t('timeline.codeLoading')}</p>;
  if (call === null) return <p className="text-[11px] text-[var(--red)]">{t('timeline.codeError')}</p>;
  if (call.withheld) return <p className="text-[11px] text-[var(--muted-foreground)]">{t('sandbox.withheld')}</p>;
  const output = (call.outputs ?? []).map((part) => part.logs).join('\n');
  return (
    <div className="space-y-1">
      <pre data-testid="timeline-sandbox-code" className="max-h-48 overflow-auto whitespace-pre-wrap break-words rounded bg-[var(--secondary)] p-2 text-[11px]">{call.code}</pre>
      {output ? (
        <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words rounded bg-[var(--secondary)] p-2 text-[11px]">{output}</pre>
      ) : <p className="text-[11px] text-[var(--muted-foreground)]">{t('sandbox.noOutput')}</p>}
    </div>
  );
}

/** Spec 040: link "Xem trao đổi →" của dòng giao việc (run con → trao đổi giữa agent); null khi không có. */
type ThreadLink = (childRunId: string) => React.ReactNode;

function StepRow({ node, drafts, devUser, name, runs, threadLink }: {
  node: TimelineNode; drafts: ReasoningDrafts; devUser: string; name: (ref: string) => string;
  runs: Record<string, RunView>; threadLink?: ThreadLink;
}) {
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState(false);
  const { item } = node;
  const duration = item.duration_ms != null ? t('timeline.seconds', { seconds: formatSeconds(item.duration_ms, i18n.language) }) : null;

  if (item.kind === 'model_step') {
    // Run của bước đang chờ người thì bước không còn "đang suy nghĩ".
    const running = item.status === 'running' && !isHumanWait(runs[item.run_id]);
    const draft = item.step_no != null ? drafts[reasoningKey(item.run_id, item.step_no)] : undefined;
    const liveText = draft && !draft.broken ? draft.text : '';
    const text = item.reasoning_summary ?? (running ? liveText : '');
    const expandable = Boolean(item.reasoning_summary) || (running && item.reasoning_requested);
    const label = running ? t('timeline.thinking')
      : t('timeline.thought', { seconds: formatSeconds(item.duration_ms ?? 0, i18n.language) });
    const outcome = !running && item.outcome_kind ? t(`timeline.outcome.${item.outcome_kind}`) : null;
    const labelNode = (
      <span className={`italic text-[var(--muted-foreground)] ${running ? 'animate-pulse' : ''}`}>{label}</span>
    );
    return (
      <li data-testid="timeline-step">
        <div className="flex items-center gap-1.5 py-0.5">
          {expandable ? (
            <button type="button" aria-expanded={open} onClick={() => setOpen((value) => !value)}
              className="flex items-center gap-1 rounded text-left hover:text-[var(--foreground)]">
              {labelNode}
              <MorphIcon icon={ChevronRight} size={12} className={`text-[var(--muted-foreground)] transition-transform ${open ? 'rotate-90' : ''}`} />
            </button>
          ) : labelNode}
          {outcome && <span className="text-[11px] text-[var(--muted-foreground)]">· {outcome}</span>}
        </div>
        {open && expandable && (
          <div className="mb-1 ml-2 border-l border-[var(--border)] pl-3 text-xs leading-5 text-[var(--muted-foreground)]">
            <p data-testid="reasoning-summary" className="whitespace-pre-wrap break-words">
              {text || t('timeline.reasoningPending')}
            </p>
            <p className="mt-1 text-[10px] italic">{t('timeline.reasoningNote')}</p>
          </div>
        )}
      </li>
    );
  }

  if (item.kind === 'tool_call') {
    const flag = item.status === 'warning' && item.quality_flag ? t('timeline.quality', { flag: item.quality_flag }) : null;
    return (
      <li data-testid="timeline-tool" className="flex items-baseline gap-1.5 py-0.5 text-xs">
        <span className="self-center"><StatusMark status={item.status} /></span>
        <span className="flex-none font-medium text-[var(--foreground)]">{item.tool_id}</span>
        <code className="min-w-0 truncate text-[11px] text-[var(--muted-foreground)]" title={item.args_preview ?? ''}>{item.args_preview}</code>
        {flag && <span className="flex-none text-[11px] text-[var(--amber)]">{flag}</span>}
        {duration && item.status !== 'running' && <span className="flex-none text-[11px] text-[var(--muted-foreground)]">{duration}</span>}
      </li>
    );
  }

  if (item.kind === 'sandbox_exec') {
    return (
      <li data-testid="timeline-sandbox" className="py-0.5 text-xs">
        <button type="button" aria-expanded={open} onClick={() => setOpen((value) => !value)}
          className="flex w-full min-w-0 items-baseline gap-1.5 text-left">
          <span className="self-center"><StatusMark status={item.status} /></span>
          <span className="flex-none font-medium text-[var(--foreground)]">{t('timeline.code')}</span>
          <code className="min-w-0 truncate text-[11px] text-[var(--muted-foreground)]">{item.code_line}</code>
          {duration && <span className="flex-none text-[11px] text-[var(--muted-foreground)]">{duration}</span>}
        </button>
        {open && <div className="ml-5 mt-1"><SandboxCallDetail item={item} devUser={devUser} /></div>}
      </li>
    );
  }

  // delegation
  const childPartial = item.child_run_id ? runs[item.child_run_id]?.partial : null;
  return (
    <li data-testid="timeline-delegation" className="py-0.5 text-xs">
      <div className="flex min-w-0 items-baseline gap-1.5">
        <span className="flex-none font-medium text-[var(--foreground)]">
          {t('timeline.delegated', { name: name(item.target_agent_ref ?? '') })}
        </span>
        {item.objective_preview && (
          <span className="min-w-0 truncate text-[11px] text-[var(--muted-foreground)]" title={item.objective_preview}>
            {item.objective_preview}
          </span>
        )}
        {childPartial && <PartialBadge partial={childPartial} testId="timeline-child-partial" />}
        {item.child_run_id && threadLink?.(item.child_run_id)}
      </div>
      {node.children.length > 0 && (
        <ul aria-label={name(item.target_agent_ref ?? '')} className="ml-1.5 mt-0.5 border-l border-[var(--border)] pl-3">
          {node.children.map((child) => (
            <StepRow key={child.item.step_id} node={child} drafts={drafts} devUser={devUser} name={name} runs={runs}
              threadLink={threadLink} />
          ))}
        </ul>
      )}
    </li>
  );
}

/**
 * Dòng hoạt động của một yêu cầu (Spec 025): khi run đang chạy là một dòng thu gọn ("A01 · đang giao việc cho A02,
 * A03 · 00:23 · 6/48 bước · 120k/1.2M token", Spec 036), bấm để mở cây đầy đủ; run kết thúc với kết quả một phần (Spec
 * 036) có nhãn lý do dừng sớm dưới dòng thu gọn và cạnh việc giao cho run con dừng sớm; run xong thì thu lại thành "Xem các bước". Mỗi bước model hiện
 * "Đang suy nghĩ…"/"Đã suy nghĩ x giây", bấm mở tóm tắt suy nghĩ (đang stream hoặc bản đã lưu). Không có bước nào
 * (run chưa chạy, không đọc được) thì không vẽ gì.
 */
export function RunTimeline({ rootRun, runs, devUser, ownStepsOnly = false, threads = [], onOpenThread, window }: {
  rootRun: RunView;
  runs: Record<string, RunView>;
  devUser: string;
  /**
   * Spec 040 (hội thoại chính): chỉ các bước của chính run này; việc giao cho agent con còn một dòng "giao việc cho B"
   * + "Xem trao đổi →", bước của agent con chỉ xem trong trao đổi. Ngân sách cây (bước/token) vẫn tính cả cây.
   */
  ownStepsOnly?: boolean;
  threads?: AgentThreadSummary[];
  onOpenThread?: (conversationId: string, threadId: string) => void;
  /** Spec 054 §3c: chỉ các bước bắt đầu trong đoạn này (khối hoạt động tách quanh chỉ dẫn của người dùng). */
  window?: ActivityWindow;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const name = (ref: string) => refDisplay(ref).label;
  const terminal = TERMINAL_RUN_STATUSES.includes(rootRun.status);
  const { view, drafts } = useRunActivity(rootRun.run_id, devUser, !terminal);
  const [expanded, setExpanded] = useState(false);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (terminal) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [terminal]);

  const allItems = (view?.items ?? []).filter((item) => !window || inWindow(item.started_at, window));
  if (!allItems.length) return null;
  const items = ownStepsOnly ? allItems.filter((item) => item.run_id === rootRun.run_id) : allItems;

  const tree = buildTimeline(items, rootRun.run_id);
  const started = Math.min(...allItems.map((item) => Date.parse(item.started_at)));
  const ended = terminal
    ? Math.max(...allItems.map((item) => Date.parse(item.finished_at ?? item.started_at)))
    : Math.max(now, started);
  const elapsed = formatElapsed(ended - started);
  const lastStep = [...allItems].reverse().find((item) => item.kind === 'model_step' && item.tree_steps_used != null);
  // Phản hồi #13: "6 bước", không bao giờ hiện trần bước ("6/48") — trần là chi tiết vận hành, không phải tiến độ.
  const treeSteps = lastStep?.tree_steps_used ? t('room.steps', { count: lastStep.tree_steps_used }) : null;
  // Spec 036: token của cả cây (lúc bắt đầu bước gần nhất) — chỉ số đã dùng, ở tooltip.
  const tokens = lastStep?.tree_tokens_used != null && lastStep.tree_token_budget
    ? t('timeline.tokens', { used: formatTokens(lastStep.tree_tokens_used) })
    : null;
  const treeRunIds = new Set([rootRun.run_id, ...descendantRuns(rootRun, runs).map(({ run }) => run.run_id)]);
  const action = currentAction(items, treeRunIds, runs, name, t);
  const providerRun = terminal ? undefined
    : Object.values(runs).find((run) => isProviderWait(run) && items.some((item) => item.run_id === run.run_id));
  const stepCount = items.filter((item) => item.kind === 'model_step').length;
  // Hội thoại không hiện giờ/thời lượng trên giao diện: dòng tóm tắt chỉ có việc và số bước; thời lượng và token ở tooltip.
  const summary = terminal
    ? [t(expanded ? 'timeline.hideSteps' : 'timeline.showSteps'), treeSteps ?? t('room.steps', { count: stepCount })]
    : [name(action.agentRef ?? rootRun.agent_ref), action.text, treeSteps];
  const summaryTitle = [elapsed, tokens].filter(Boolean).join(' · ');

  const threadByChildRun = new Map(threads.flatMap((thread) => (thread.child_run_id ? [[thread.child_run_id, thread] as const] : [])));
  const threadLink: ThreadLink | undefined = onOpenThread ? (childRunId) => {
    const thread = threadByChildRun.get(childRunId);
    return thread ? (
      <button type="button" data-testid="timeline-thread-link" className="flex-none text-[11px] text-[var(--blue)] hover:underline"
        onClick={() => onOpenThread(thread.conversation_id, thread.thread_id)}>
        {t('threads.open')}
      </button>
    ) : null;
  } : undefined;

  return (
    <section aria-label={t('timeline.region', { name: name(rootRun.agent_ref) })} className="text-[13px]">
      <button type="button" aria-expanded={expanded} onClick={() => setExpanded((value) => !value)}
        data-testid="timeline-summary" title={summaryTitle || undefined}
        className="group flex max-w-full items-center gap-1.5 rounded-md py-0.5 text-left text-xs text-[var(--muted-foreground)] hover:text-[var(--foreground)]">
        {!terminal && <span aria-hidden="true" className="h-1.5 w-1.5 flex-none animate-pulse rounded-full bg-[var(--blue)]" />}
        <span className="min-w-0 truncate">{summary.filter(Boolean).join(' · ')}</span>
        <MorphIcon icon={ChevronDown} size={13} className={`flex-none opacity-60 transition-transform ${expanded ? '' : '-rotate-90'}`} />
      </button>
      {rootRun.status === 'succeeded' && rootRun.partial && (
        <div className="mt-0.5"><PartialBadge partial={rootRun.partial} testId="timeline-partial" /></div>
      )}
      {providerRun && <div className="mt-0.5"><ProviderDownStatus run={providerRun} label={false} /></div>}
      {expanded && (
        <ul aria-label={t('timeline.tree')} className="ml-[5px] mt-1 border-l border-[var(--border)] pl-3">
          {tree.map((node) => (
            <StepRow key={node.item.step_id} node={node} drafts={drafts} devUser={devUser} name={name} runs={runs}
              threadLink={threadLink} />
          ))}
        </ul>
      )}
    </section>
  );
}
