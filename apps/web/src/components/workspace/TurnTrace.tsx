/**
 * Vết theo thời gian của lượt agent gốc (Spec 062 D19–D20, 10/10/2026; kiểu transcript Claude Code).
 *
 * Mỗi việc của agent gốc là một dòng tại đúng lúc nó xảy ra trong luồng chính; dòng đang chạy nói dạng tiếp diễn
 * ("◌ Đang tra cứu tài liệu …"), xong thì **chính dòng đó** thành kết quả ("Tra cứu tài liệu …"; sửa đổi 12/10: không
 * dấu ✓) tại chỗ — không dời
 * xuống cuối. Không có suy nghĩ của model (D20): chỉ việc đã làm và câu tiến độ agent viết. Sửa đổi 12/10/2026: các việc
 * liền nhau (không có gì agent "nói" xen giữa) thu thành một dòng nhóm, mở ra mới thấy từng việc.
 *
 * - `TraceLine`: một lời gọi tool / đọc kỹ năng / chạy code (dòng hoạt động, Spec 025). Nhãn là `activity_label`
 *   (platform dựng từ tên tool + args, đã bỏ ID máy); không có thì theo loại việc. Bấm dòng xem chi tiết.
 * - `TraceGroup` (sửa đổi 12/10/2026): các việc liền nhau của một agent gộp thành một dòng thu gọn bằng lời thường —
 *   luồng chính (agent gốc) và khung luồng (agent con) dùng chung.
 * - `ResultLine`: việc agent gốc giao đã kết thúc ("@A04 xong · <tên bước / tên việc>"), bấm mở luồng của việc.
 * - `TaskMessageLine` (Spec 066 §4): agent gốc nhắn vào việc đang chạy ("Nhắn @A02: <câu đầu>"), bấm mở luồng của việc.
 * - `RunActivitySource` / `RunPlanSource`: đọc dòng hoạt động / kế hoạch của một run gốc cho dòng thời gian (không vẽ gì).
 */
import React from 'react';
import { useTranslation } from 'react-i18next';
import {
  getRunSandboxExecutions, type AgentThreadSummary, type PlanView, type RunActivityItem, type RunView,
  type SandboxExecutionsView,
} from '../../api/client';
import { useRunActivity } from '../../api/useRunActivity';
import { MorphIcon } from '../common/MorphIcon';
import { Clock } from 'lucide';
import { WorkingDot } from './InlineAgentThread';
import { Mention } from './Mentions';
import { stripCitations } from './displayText';
import { shortTaskTitle } from './StepCards';
import { actionOf, capitalize, readableToolLabel, tallyActions, tallyParts } from './turnSummary';
import { formatMs } from './traceParts';
import { CodeOutput, CodeView } from '../common/CodeView';
import { finishedActivity, publishActivity } from './liveStatus';
import { runTreeKey, useRunPlan } from './PlanCard';
import { TERMINAL_RUN_STATUSES } from './apiLabels';

type Mark = 'running' | 'done' | 'warning' | 'failed' | 'waiting' | 'idle';

const MARK: Record<Exclude<Mark, 'running' | 'waiting' | 'done'>, { char: string; className: string }> = {
  warning: { char: '⚠', className: 'text-[var(--amber)]' },
  failed: { char: '✕', className: 'text-[var(--red)]' },
  idle: { char: '○', className: 'text-[var(--muted-foreground)]' },
};

/** Dấu đầu dòng vết: vòng quay khi đang chạy, đồng hồ khi chờ duyệt, ⚠ / ✕ khi có vấn đề. Sửa đổi 12/10/2026: việc xong
 * bình thường **không có dấu** (nhiều ✓ xanh gây rối mắt) — dòng bắt đầu thẳng bằng chữ. */
export function TraceMark({ mark }: { mark: Mark }) {
  if (mark === 'done') return null;
  if (mark === 'running') return <WorkingDot />;
  if (mark === 'waiting') return <MorphIcon icon={Clock} size={13} className="flex-none text-[var(--amber)]" />;
  const glyph = MARK[mark];
  return <span aria-hidden="true" className={`w-3 flex-none text-center leading-none ${glyph.className}`}>{glyph.char}</span>;
}

/** Nhãn đọc được của một việc trong dòng hoạt động ("tra cứu tài liệu …", "đọc kỹ năng …", "chạy code"). */
export function traceLabel(item: RunActivityItem, t: (key: string) => string): string {
  if (item.kind === 'sandbox_exec') return t('trace.code');
  // Sửa 12/10/2026: không bao giờ hiện tool id/args thô (nhãn kiểu cũ đã lưu) — thay bằng loại việc.
  const label = stripCitations(readableToolLabel(item)).trim();
  return label || t(`turn.activity.${actionOf(item) ?? 'tool'}`);
}

const SUFFIX: Partial<Record<RunActivityItem['status'], string>> = {
  warning: 'trace.warning', error: 'trace.error', denied: 'trace.denied', waiting: 'trace.waiting',
};

/** Dấu của một việc: đang chạy (run chưa kết thúc), mất sự kiện xong (○), xong, cảnh báo, chờ duyệt, lỗi. */
function markOf(item: RunActivityItem, ended: boolean): Mark {
  if (item.status === 'running') return ended ? 'idle' : 'running';
  return item.status === 'ok' ? 'done' : item.status === 'warning' ? 'warning'
    : item.status === 'waiting' ? 'waiting' : 'failed';
}

/** Mức nặng của dấu khi gộp nhóm: dấu nặng nhất đại diện cho cả nhóm. */
const MARK_RANK: Record<Mark, number> = { running: 5, failed: 4, warning: 3, waiting: 2, idle: 1, done: 0 };

/** Dấu của từng việc khi tính dấu nhóm (F13, sửa đổi 12/10/2026): việc lỗi đã được gỡ — sau nó trong nhóm có lời gọi cùng
 * tool thành công — chỉ tính ⚠; dòng của chính việc lỗi vẫn ✕. */
function groupMarks(calls: TraceCall[], marks: Mark[]): Mark[] {
  return marks.map((mark, index) => (mark === 'failed' && calls.slice(index + 1).some((call, offset) =>
    call.item.tool_id === calls[index].item.tool_id && marks[index + 1 + offset] === 'done') ? 'warning' : mark));
}

/**
 * Một việc của agent: lời gọi tool (hoặc đọc kỹ năng) và — với `sandbox_run` — bản ghi chạy code của chính lời gọi đó
 * (`exec`, dòng `sandbox_exec` cùng run, cùng lượt model). Hai bản ghi của một lần chạy code là **một** dòng.
 */
export interface TraceCall {
  item: RunActivityItem;
  exec?: RunActivityItem;
}

/** Ghép các mục của dòng hoạt động thành việc (sửa đổi 12/10/2026): `sandbox_exec` ghép vào lời gọi `sandbox_run` cùng
 * run và cùng lượt (theo thứ tự); không tìm được lời gọi thì đứng riêng. */
export function traceCalls(items: RunActivityItem[]): TraceCall[] {
  const calls: TraceCall[] = items.filter((item) => item.kind !== 'sandbox_exec').map((item) => ({ item }));
  for (const exec of items.filter((item) => item.kind === 'sandbox_exec')) {
    const owner = calls.find((call) => !call.exec && call.item.kind === 'tool_call' && call.item.tool_id === 'sandbox_run'
      && call.item.run_id === exec.run_id && call.item.step_no != null && call.item.step_no === exec.step_no);
    if (owner) owner.exec = exec;
    else calls.push({ item: exec });
  }
  return calls.sort((a, b) => (Date.parse(a.item.started_at) || 0) - (Date.parse(b.item.started_at) || 0));
}

/** Phần nhìn thấy của một dòng vết: dấu + nhãn đọc được ("Đọc kỹ năng …", "Đang tra cứu tài liệu …"). */
function TraceLineBody({ item, ended }: { item: RunActivityItem; ended: boolean }) {
  const { t } = useTranslation();
  const label = traceLabel(item, t);
  const mark = markOf(item, ended);
  const running = mark === 'running';
  const suffix = SUFFIX[item.status];
  const text = running ? t('trace.running', { label }) : `${capitalize(label)}${suffix ? ` · ${t(suffix)}` : ''}`;
  return (
    <span data-testid="trace-line" data-status={running ? 'running' : item.status} data-tool={item.tool_id ?? item.kind}
      className="flex min-w-0 items-center gap-1.5">
      <TraceMark mark={mark} />
      <span className="min-w-0 truncate" title={text}>{text}</span>
    </span>
  );
}

const LINE = 'msg-prose flex min-w-0 max-w-full items-center gap-1 rounded-md text-left text-[length:var(--chat-small)] leading-6 text-[var(--muted-foreground)] hover:text-[var(--foreground)]';

/**
 * Một việc của agent (một dòng, kiểu Claude Code). Bấm dòng mở chi tiết ngay dưới: tham số, trạng thái, thời lượng, cỡ
 * kết quả (nội dung kết quả tool không được lưu — quyết định 01/10); chạy code thì code + output qua API sandbox. `ended`:
 * run đã kết thúc — dòng còn "running" (mất sự kiện xong) không quay mãi.
 */
export function TraceLine({ call, ended = false, devUser }: { call: TraceCall; ended?: boolean; devUser: string }) {
  const [open, setOpen] = React.useState(false);
  return (
    <div data-testid="trace-call" className="min-w-0">
      <button type="button" aria-expanded={open} onClick={() => setOpen((value) => !value)} className={LINE}>
        <TraceLineBody item={call.item} ended={ended} />
        <span aria-hidden="true" className="flex-none opacity-60">{open ? '⌄' : '›'}</span>
      </button>
      {open && <TraceDetail call={call} devUser={devUser} />}
    </div>
  );
}

/**
 * Nhóm việc liền nhau của một agent (sửa đổi 12/10/2026, kiểu Claude Code): agent nói → nhóm việc → agent nói → nhóm
 * việc. Thu gọn mặc định (cả khi đang chạy) thành một dòng bằng lời thường ("Đọc 2 kỹ năng · tra 1 tài liệu ›", không
 * dấu ✓); đang
 * chạy thì vòng quay + việc mới nhất ("Đang tra cứu tài liệu …"); có việc lỗi/cảnh báo thì dấu ✕/⚠. Mở ra: mỗi việc một
 * dòng, bấm dòng xem chi tiết. Nhóm chỉ một việc thì hiện thẳng dòng của việc đó. Dùng chung cho luồng chính (agent gốc)
 * và khung luồng (agent con).
 */
export function TraceGroup({ items, ended = false, devUser }: { items: RunActivityItem[]; ended?: boolean; devUser: string }) {
  const { t } = useTranslation();
  const [open, setOpen] = React.useState(false);
  const calls = traceCalls(items);
  if (calls.length === 0) return null;
  if (calls.length === 1) return <TraceLine call={calls[0]} ended={ended} devUser={devUser} />;
  const marks = calls.map((call) => markOf(call.item, ended));
  const mark = groupMarks(calls, marks).reduce<Mark>((worst, next) => (MARK_RANK[next] > MARK_RANK[worst] ? next : worst), 'done');
  const runningIndex = marks.lastIndexOf('running');
  const parts = tallyParts(tallyActions(calls.map((call) => call.item)), t, (ref) => ref);
  const summary = runningIndex >= 0 ? t('trace.running', { label: traceLabel(calls[runningIndex].item, t) })
    : parts.length ? capitalize(parts.join(' · ')) : t('trace.calls', { count: calls.length });
  const state = mark === 'failed' ? t('trace.groupFailed') : mark === 'warning' ? t('trace.groupWarning') : '';
  return (
    <div data-testid="trace-group" data-status={mark} className="min-w-0">
      <button type="button" aria-expanded={open} onClick={() => setOpen((value) => !value)} data-testid="trace-group-summary"
        className={LINE}>
        <span className="flex min-w-0 items-center gap-1.5">
          <TraceMark mark={mark} />
          <span className="min-w-0 truncate" title={summary}>{summary}</span>
          {state && <span className="sr-only"> · {state}</span>}
        </span>
        <span aria-hidden="true" className="flex-none opacity-60">{open ? '⌄' : '›'}</span>
      </button>
      {open && (
        <div data-testid="trace-group-items" className="ml-[5px] flex flex-col border-l border-[var(--border)] pl-3">
          {calls.map((call) => <TraceLine key={call.item.step_id} call={call} ended={ended} devUser={devUser} />)}
        </div>
      )}
    </div>
  );
}

/** Tham số dạng JSON của dòng hoạt động (đã rút gọn ở backend — có thể bị cắt, khi đó trả về null). */
function parseArgs(preview: string | null | undefined): Record<string, unknown> | null {
  if (!preview) return null;
  try {
    const value: unknown = JSON.parse(preview);
    return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : null;
  } catch {
    return null;
  }
}

/** Chi tiết của một việc: chỉ dữ liệu đã có ở dòng hoạt động (và code + output của lần chạy code qua API sandbox). */
function TraceDetail({ call, devUser }: { call: TraceCall; devUser: string }) {
  const { t, i18n } = useTranslation();
  const { item, exec } = call;
  const sandbox = item.kind === 'sandbox_exec' ? item : exec;
  const args = parseArgs(item.args_preview);
  const skill = item.tool_id === 'skill_load';
  const code = (text: string) => <code className="mono break-all">{text}</code>;
  const rows: [string, React.ReactNode][] = [];
  if (item.kind === 'tool_call' && item.tool_id) rows.push([t('trace.detail.tool'), code(item.tool_id)]);
  if (skill && typeof args?.skill_id === 'string') rows.push([t('trace.detail.skill'), code(args.skill_id)]);
  if (skill && typeof args?.path === 'string' && args.path) rows.push([t('trace.detail.path'), code(args.path)]);
  rows.push([t('trace.detail.status'), t(`trace.status.${item.status}`)]);
  const duration = item.duration_ms ?? sandbox?.duration_ms;
  if (duration != null) rows.push([t('trace.detail.duration'), formatMs(duration, i18n.language)]);
  if (item.result_chars != null) {
    rows.push([t('trace.detail.result'), t('trace.detail.resultChars', { count: item.result_chars })]);
  }
  const showArgs = !!item.args_preview && !skill && !sandbox;
  return (
    <div data-testid="trace-detail"
      className="mb-1.5 ml-[5px] mt-0.5 flex min-w-0 flex-col gap-2 border-l border-[var(--border)] pl-3 text-[length:var(--chat-meta)] text-[var(--muted-foreground)]">
      <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-3 gap-y-0.5">
        {rows.map(([label, value]) => (
          <React.Fragment key={label}>
            <dt>{label}</dt>
            <dd className="min-w-0 text-[var(--foreground)]">{value}</dd>
          </React.Fragment>
        ))}
      </dl>
      {showArgs && (
        <div>
          <p className="mb-0.5">{t('trace.detail.args')}</p>
          <pre data-testid="trace-args"
            className="mono max-h-48 overflow-auto whitespace-pre-wrap rounded-lg border border-[var(--border)] bg-[var(--secondary)] px-3 py-2 text-xs leading-5 text-[var(--foreground)] [overflow-wrap:anywhere]">
            {args ? JSON.stringify(args, null, 2) : item.args_preview}
          </pre>
        </div>
      )}
      {sandbox?.call_id ? <SandboxCallDetail runId={sandbox.run_id} callId={sandbox.call_id} devUser={devUser} />
        : item.kind === 'tool_call' && <p>{t('trace.detail.noOutput')}</p>}
    </div>
  );
}

/** Code + output của đúng một lần chạy code (API sandbox của run, cùng quyền như thẻ code: không đủ quyền thì ẩn). */
function SandboxCallDetail({ runId, callId, devUser }: { runId: string; callId: string; devUser: string }) {
  const { t } = useTranslation();
  const [state, setState] = React.useState<{ view?: SandboxExecutionsView; error?: boolean }>({});
  React.useEffect(() => {
    const controller = new AbortController();
    getRunSandboxExecutions(runId, { devUser, signal: controller.signal })
      .then((view) => setState({ view }))
      .catch((cause) => {
        if (controller.signal.aborted || (cause instanceof DOMException && cause.name === 'AbortError')) return;
        setState({ error: true });
      });
    return () => controller.abort();
  }, [runId, devUser]);
  if (state.error) return <p role="alert" className="text-[var(--red)]">{t('sandbox.loadError')}</p>;
  if (!state.view) return <p>{t('trace.detail.loading')}</p>;
  const execution = state.view.items.find((item) => item.call_id === callId);
  if (!execution) return <p>{t('trace.detail.noExecution')}</p>;
  if (execution.withheld) return <p>{t('sandbox.withheld')}</p>;
  const output = (execution.outputs ?? []).map((part) => part.logs).join('\n');
  return (
    <div className="flex min-w-0 flex-col gap-2 text-[length:var(--chat-small)]">
      <div data-testid="sandbox-code"><CodeView code={execution.code ?? ''} language="python" /></div>
      {output ? <div data-testid="sandbox-output"><CodeOutput text={output} /></div> : <p>{t('sandbox.noOutput')}</p>}
    </div>
  );
}

/** Việc agent gốc giao đã kết thúc: "@A04 xong · <tên bước>" (không dấu ✓; ⚠/✕ khi xong một phần / không xong), bấm
 * mở luồng của việc; brief vẫn chỉ ở luồng (D1). */
export function ResultLine({ thread, onOpen }: { thread: AgentThreadSummary; onOpen?: (thread: AgentThreadSummary) => void }) {
  const { t } = useTranslation();
  const title = thread.plan_step ? stripCitations(thread.plan_step.title) : shortTaskTitle(thread.objective_preview);
  const mark: Mark = thread.status === 'done' ? 'done' : thread.status === 'partial' ? 'warning' : 'failed';
  const state = t(thread.status === 'done' ? 'trace.resultDone' : thread.status === 'partial' ? 'trace.resultPartial'
    : 'trace.resultFailed');
  const body = (
    <>
      <TraceMark mark={mark} />
      {/* Tên agent giữ một dòng; phần tên việc phía sau mới là phần bị cắt khi hẹp. */}
      <span className="flex-none whitespace-nowrap"><Mention refId={`agent:${thread.to_agent_ref}`} interactive={!onOpen} /></span>
      <span className="flex-none">{state}</span>
      {title && <span className="min-w-0 truncate">· {title}</span>}
    </>
  );
  // max-w-full: nút co theo nội dung nên không có giới hạn này thì dòng dài tràn khỏi cột tin ở màn hẹp (tên việc phải cắt).
  const className = 'msg-prose flex min-w-0 max-w-full items-center gap-1.5 text-left text-[length:var(--chat-small)] leading-6 text-[var(--muted-foreground)]';
  return onOpen ? (
    <button type="button" data-testid="trace-result" data-status={thread.status} onClick={() => onOpen(thread)}
      className={`${className} rounded-md hover:text-[var(--foreground)]`}>
      {body}
    </button>
  ) : <p data-testid="trace-result" data-status={thread.status} className={className}>{body}</p>;
}

/** Spec 066 §4: lần agent gốc nhắn vào việc đang chạy (`task_message`) — một dòng vết "Nhắn @A02: <câu đầu>" (nhãn do
 * platform dựng), bấm mở luồng của việc (`assignment_id` trong tham số). Không có câu trả lời riêng ở luồng chính. */
export function TaskMessageLine({ item, onOpen }: { item: RunActivityItem; onOpen?: (threadId: string) => void }) {
  const { t } = useTranslation();
  const args = parseArgs(item.args_preview);
  const assignment = typeof args?.assignment_id === 'string' ? args.assignment_id : null;
  const label = capitalize(traceLabel(item, t));
  const failed = item.status !== 'ok' && item.status !== 'running';
  const text = failed ? `${label} · ${t('trace.error')}` : label;
  const body = (
    <span className="flex min-w-0 items-center gap-1.5">
      <TraceMark mark={failed ? 'failed' : 'done'} />
      <span className="min-w-0 truncate" title={text}>{text}</span>
    </span>
  );
  return assignment && onOpen ? (
    <button type="button" data-testid="trace-task-message" data-status={item.status} onClick={() => onOpen(assignment)}
      className={LINE}>
      {body}
      <span aria-hidden="true" className="flex-none opacity-60">›</span>
    </button>
  ) : <p data-testid="trace-task-message" data-status={item.status} className={LINE}>{body}</p>;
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
  const activity = useRunActivity(run.run_id, viewer, !terminal, !cached, terminal);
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
