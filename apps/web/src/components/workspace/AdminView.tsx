import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { formatDateTime } from '../../lib/locale';
import {
  ApiError,
  createAdminRole,
  createTemplateChange,
  deleteAdminRole,
  getAdminConnectors,
  getAdminOverview,
  listTemplateChanges,
  getAdminRoles,
  getAdminTemplateDiff,
  listAdminApprovals,
  listAdminAudit,
  listAdminRequests,
  getAdminTraces,
  listAdminRuns,
  listAdminTemplateVersions,
  updateAdminRole,
  type AdminQuery,
  type AdminRunView,
  type RoleAction,
  type RoleView,
  type RunStatus,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { useDirectory } from '../../api/useDirectory';
import { useAgentStats } from './agentStats';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion, SkeletonTable } from '../common/Loading';
import { Dropdown, type DropdownOption } from '../common/Dropdown';
import { Modal } from '../common/Modal';
import { TabPanel } from '../common/TabPanel';
import { RUN_STATUS_TONE, STATUS_TONE_BADGE_CLASS, type StatusTone } from './apiLabels';
import { RefName } from './identityDisplay';
import { AdminTraceDialog } from './AdminTraceDialog';
import { TraceExplorer, type TraceHead } from './TraceExplorer';
import { LangSmithStates, RunMonitoring } from './RunMonitoring';
import { ROLE_ACTIONS } from './roleActions';
import { TemplateChangesTab } from './TemplateChangesTab';
import { TEMPLATE_CHANGE_REQUESTS_UI } from '../../lib/features';
import { TemplateEditorView } from './templateEditor/TemplateEditorView';
import { Disclosure } from '../common/Disclosure';

type Tab = 'overview' | 'runs' | 'trace' | 'approvals' | 'connectors' | 'roles' | 'changes' | 'audit' | 'template';
// Thứ tự như mock admin: Tổng quan, Template (màn sửa), rồi các tab vận hành.
// Spec 065 §8: tab "Yêu cầu sửa Template" (Spec 058) đã tháo — thay bằng trang Tickets.
const TABS: Tab[] = ['overview', 'template', 'runs', 'trace', 'approvals', 'connectors', 'roles', 'changes', 'audit']
  .filter((tab) => TEMPLATE_CHANGE_REQUESTS_UI || tab !== 'changes') as Tab[];
type Range = 'all' | 'h1' | 'h24' | 'd7';
const RANGE_MS: Record<Exclude<Range, 'all'>, number> = { h1: 3_600_000, h24: 86_400_000, d7: 604_800_000 };
const RUN_STATUSES: RunStatus[] = ['queued', 'running', 'waiting_children', 'waiting_human', 'waiting_parent', 'succeeded', 'failed', 'cancelled'];
const REQUEST_STATUSES = ['queued', 'active', 'failed', 'finished', 'cancelled'] as const;

interface AdminViewProps {
  devUser: string;
  /** Tab mở sẵn (thông báo "có yêu cầu sửa Template" mở tab duyệt); sai tên thì mở Tổng quan. */
  initialTab?: string;
}

interface Paged<T> {
  items: T[];
  next_cursor?: string | null;
}

/** Trang đầu theo bộ lọc + "Tải thêm" theo `next_cursor`; đổi bộ lọc thì đọc lại từ đầu. */
function usePagedList<T>(
  load: (cursor: string | undefined, signal?: AbortSignal) => Promise<Paged<T>>, deps: readonly unknown[], cacheKey: string
) {
  const first = useApiResource((signal) => load(undefined, signal), deps, undefined, cacheKey);
  const [extra, setExtra] = useState<T[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState<ApiError | null>(null);
  useEffect(() => {
    setExtra([]);
    setMoreError(null);
    setCursor(first.data?.next_cursor ?? null);
  }, [first.data]);
  const loadMore = useCallback(async () => {
    if (!cursor) return;
    setLoadingMore(true);
    try {
      const page = await load(cursor);
      setExtra((items) => [...items, ...page.items]);
      setCursor(page.next_cursor ?? null);
    } catch (cause) {
      setMoreError(cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) }));
    } finally {
      setLoadingMore(false);
    }
  }, [cursor, load]);
  return {
    items: [...(first.data?.items ?? []), ...extra], loading: first.loading, error: first.error ?? moreError,
    reload: first.reload, hasMore: Boolean(cursor), loadMore, loadingMore,
  };
}

function sinceOf(range: Range): string | undefined {
  return range === 'all' ? undefined : new Date(Date.now() - RANGE_MS[range]).toISOString();
}

function formatTime(value: string | null | undefined): string {
  return value ? formatDateTime(value) : '—';
}

const TH = 'text-left font-medium text-[13px] whitespace-nowrap text-[var(--muted-foreground)] py-2.5 px-3 border-b border-[var(--border)]';
const TD = 'py-2.5 px-3 align-middle';

function Table({ label, headers, children, empty, bare = false }: { label: string; headers: string[]; children: React.ReactNode; empty: boolean; bare?: boolean }) {
  const { t } = useTranslation();
  return (
    <div className={bare ? 'overflow-hidden' : 'rounded-xl border border-[var(--border)] bg-[var(--background)] overflow-hidden'}>
      <div className="overflow-x-auto">
        <table className="w-full text-[13px] border-collapse" aria-label={label}>
          <thead>
            <tr className="bg-[var(--sidebar)]">{headers.map((header) => <th key={header} className={TH}>{header}</th>)}</tr>
          </thead>
          <tbody>{children}</tbody>
        </table>
      </div>
      {empty && <p className="p-6 text-center text-xs text-[var(--muted-foreground)]">{t('admin.empty')}</p>}
    </div>
  );
}

function Row({ children }: { children: React.ReactNode }) {
  return <tr className="border-b border-[var(--border)] last:border-b-0">{children}</tr>;
}

/** Mã dạng `run_<32 hex>` rất dài khó đọc trong bảng: hiện 8 ký tự đầu, mã đầy đủ ở tooltip và trong ngăn trace. */
function shortId(value: string): string {
  const match = /^([a-z]+)_([0-9a-f]{32})$/.exec(value);
  return match ? `${match[1]}_${match[2].slice(0, 8)}…` : value;
}

function IdText({ value }: { value: string | null | undefined }) {
  return value ? <span className="mono whitespace-nowrap" title={value}>{shortId(value)}</span> : <>—</>;
}

function Mono({ value }: { value: string | number | null | undefined }) {
  return value === null || value === undefined || value === '' ? <>—</> : <span className="mono break-all">{value}</span>;
}

function LoadMore({ hasMore, loadingMore, onLoadMore }: { hasMore: boolean; loadingMore: boolean; onLoadMore: () => void }) {
  const { t } = useTranslation();
  if (!hasMore) return null;
  return (
    <div className="flex justify-center">
      <button type="button" className="btn ghost" onClick={onLoadMore} disabled={loadingMore}>
        {loadingMore ? t('admin.loadingMore') : t('admin.loadMore')}
      </button>
    </div>
  );
}

/** `columns`: số cột của bảng thật, để skeleton giữ đúng khung bảng trong lúc tải. */
function ListState({ loading, error, onRetry, columns }: { loading: boolean; error: ApiError | null; onRetry: () => void; columns: number }) {
  const { t } = useTranslation();
  if (error) return <ApiErrorBanner error={error} onRetry={onRetry} />;
  if (loading) return <LoadingRegion loading label={t('admin.loading')} skeleton={<SkeletonTable columns={columns} />} />;
  return null;
}

function RangeFilter({ value, onChange }: { value: Range; onChange: (value: Range) => void }) {
  const { t } = useTranslation();
  const options: DropdownOption<Range>[] = (['all', 'h1', 'h24', 'd7'] as const).map((item) => ({ value: item, label: t(`admin.range.${item}`) }));
  return <Dropdown<Range> options={options} value={value} onChange={onChange} showCheckmark aria-label={t('admin.range.label')} />;
}

// --- Tổng quan ---

export function OverviewTab({ devUser }: AdminViewProps) {
  const { t } = useTranslation();
  const overview = useApiResource((signal) => getAdminOverview({ devUser, signal }), [devUser], undefined, `admin:overview:${devUser}`);
  if (overview.error) return <ApiErrorBanner error={overview.error} onRetry={overview.reload} />;
  if (overview.loading || !overview.data) return <LoadingRegion loading label={t('admin.loading')} />;
  const data = overview.data;
  // Class đầy đủ (không ghép chuỗi) để Tailwind quét được.
  const blue = 'text-[var(--blue)]';
  const amber = 'text-[var(--amber)]';
  const red = 'text-[var(--red)]';
  // Mỗi cột là một nhóm chỉ số. `now` = theo trạng thái hiện tại, không lọc lúc tạo; `24h` = sự kiện trong cửa sổ 24 giờ
  // theo thời điểm xảy ra (platform-core §15), nên mỗi dòng ghi rõ thuộc loại nào.
  type Stat = [key: string, value: number, tone: string, scope: 'now' | '24h'];
  const columns: { key: string; stats: Stat[]; system?: boolean }[] = [
    { key: 'colRuns', stats: [['runsRunning', data.runs_running, blue, 'now'], ['runsWaiting', data.runs_waiting, amber, 'now'],
      ['runsFailed', data.runs_failed, red, '24h']] },
    { key: 'colApprovals', stats: [['approvalsPending', data.approvals_pending, amber, 'now'], ['approvalsExpired', data.approvals_expired, red, '24h'],
      ['deadLetters', data.dead_letters, red, '24h']] },
    { key: 'colSystem', stats: [['toolCallErrors', data.tool_call_errors, red, '24h']], system: true },
  ];
  return (
    <div className="space-y-4">
      <p className="text-xs text-[var(--muted-foreground)]">{t('admin.overview.scopeHint', { time: formatTime(data.window_start) })}</p>
      <div className="grid gap-4 md:grid-cols-3">
        {columns.map((column) => (
          <section key={column.key} aria-label={t(`admin.overview.${column.key}`)} className="rounded-xl border border-[var(--border)] bg-[var(--background)] overflow-hidden">
            <h2 className="border-b border-[var(--border)] bg-[var(--sidebar)] px-4 py-2.5 text-sm font-semibold">{t(`admin.overview.${column.key}`)}</h2>
            <div className="divide-y divide-[var(--border)]">
              {column.stats.map(([key, value, tone, scope]) => (
                <section key={key} aria-label={t(`admin.overview.${key}`)} className="flex items-baseline justify-between gap-3 px-4 py-3">
                  <div className="min-w-0">
                    <p className="text-sm">{t(`admin.overview.${key}`)}</p>
                    <p className="text-xs text-[var(--muted-foreground)]">{t(scope === 'now' ? 'admin.overview.scopeNow' : 'admin.overview.scopeWindow')}</p>
                  </div>
                  <p className={`text-2xl font-bold tabular-nums ${value > 0 ? tone : ''}`}>{value}</p>
                </section>
              ))}
              {column.system && (
                <dl className="space-y-2 px-4 py-3 text-xs">
                  <div className="flex items-baseline justify-between gap-3">
                    <dt className="text-[var(--muted-foreground)]">{t('admin.overview.tracing')}</dt>
                    <dd className="text-right">{t(data.tracing_enabled ? 'admin.overview.tracingOn' : 'admin.overview.tracingOff')}</dd>
                  </div>
                  <div className="flex items-baseline justify-between gap-3">
                    <dt className="text-[var(--muted-foreground)]">{t('admin.overview.traceLinks')}</dt>
                    <dd className="text-right">{t(data.trace_links_enabled ? 'admin.overview.traceLinksOn' : 'admin.overview.traceLinksOff')}</dd>
                  </div>
                </dl>
              )}
            </div>
          </section>
        ))}
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <RunsChartCard devUser={devUser} />
        <TemplateCard devUser={devUser} />
      </div>
    </div>
  );
}

/** Thẻ "Lượt chạy 24 giờ gần nhất": mỗi cột là một giờ, cột đỏ là giờ có run lỗi (số liệu từ `agent-stats`). */
function RunsChartCard({ devUser }: AdminViewProps) {
  const { t } = useTranslation();
  const stats = useAgentStats(devUser);
  const total = stats.hourly.reduce((sum, value) => sum + value, 0);
  const failed = stats.hourlyFailed.reduce((sum, value) => sum + value, 0);
  const peak = Math.max(...stats.hourly, 1);
  return (
    <section aria-label={t('admin.overview.chartTitle')} className="rounded-xl border border-[var(--border)] bg-[var(--background)] overflow-hidden">
      <div className="flex flex-wrap items-center gap-2 border-b border-[var(--border)] bg-[var(--sidebar)] px-4 py-2.5">
        <h2 className="text-sm font-semibold">{t('admin.overview.chartTitle')}</h2>
        {!stats.failed && !stats.loading ? (
          <span className="ml-auto rounded-full border border-[var(--border)] px-2 py-0.5 text-xs text-[var(--muted-foreground)]">
            {t('admin.overview.chartTotals', { total, failed })}
          </span>
        ) : null}
      </div>
      <div className="p-4">
        {stats.failed ? <p className="text-xs text-[var(--muted-foreground)]">{t('admin.overview.chartUnavailable')}</p> : (
          <>
            <div className="flex h-24 items-end gap-[3px]" role="img" aria-label={t('admin.overview.chartLabel', { total, failed })}>
              {stats.hourly.map((value, index) => (
                <span key={index} className={`flex-1 rounded-t-sm ${stats.hourlyFailed[index] ? 'bg-[var(--red)]' : 'bg-[var(--blue)] opacity-75'}`}
                  style={{ height: `${Math.max((value / peak) * 100, value ? 4 : 1)}%`, minWidth: 3 }}
                  title={t('admin.overview.chartBar', { hour: index - 23, runs: value, failed: stats.hourlyFailed[index] })} />
              ))}
            </div>
            <div className="mt-1 flex justify-between text-[11px] text-[var(--muted-foreground)]">
              <span>{t('admin.overview.chartStart')}</span><span>{t('admin.overview.chart18')}</span><span>{t('admin.overview.chartMid')}</span><span>{t('admin.overview.chart6')}</span><span>{t('admin.overview.chartNow')}</span>
            </div>
          </>
        )}
      </div>
    </section>
  );
}

/** Thẻ "Template hiện hành": version đang áp dụng, số agent (và số yêu cầu sửa Spec 058 chờ duyệt khi bật cờ). */
function TemplateCard({ devUser }: AdminViewProps) {
  const { t } = useTranslation();
  const { agents } = useDirectory();
  const versions = useApiResource((signal) => listAdminTemplateVersions({ devUser, signal, query: { limit: 1 } }), [devUser]);
  // Spec 065 §8: yêu cầu sửa Template (Spec 058) đã tháo UI → không đếm (cùng cờ).
  const pending = useApiResource((signal) => TEMPLATE_CHANGE_REQUESTS_UI
    ? listTemplateChanges({ devUser, signal, status: 'pending' }) : Promise.resolve(null), [devUser]);
  const current = versions.data?.items.find((item) => item.current) ?? versions.data?.items[0];
  const row = (label: string, value: React.ReactNode) => (
    <div className="flex items-baseline justify-between gap-3"><dt className="text-[var(--muted-foreground)]">{label}</dt><dd className="text-right">{value}</dd></div>
  );
  return (
    <section aria-label={t('admin.overview.templateCard')} className="rounded-xl border border-[var(--border)] bg-[var(--background)] overflow-hidden">
      <h2 className="border-b border-[var(--border)] bg-[var(--sidebar)] px-4 py-2.5 text-sm font-semibold">{t('admin.overview.templateCard')}</h2>
      <dl className="space-y-2.5 p-4 text-xs">
        {row(t('admin.overview.templateName'), current ? <span className="badge mono">{current.template_id} · v{current.version}</span> : '—')}
        {row(t('admin.overview.templateSavedBy'), current ? `${current.created_by} · ${formatTime(current.created_at)}` : '—')}
        {row(t('admin.overview.templateAgents'), <b className="mono">{agents.length}</b>)}
        {TEMPLATE_CHANGE_REQUESTS_UI && row(t('admin.overview.templatePending'), pending.error ? '—' : <b className="mono">{pending.data?.items?.length ?? 0}</b>)}
      </dl>
    </section>
  );
}

// --- Runs & hàng đợi ---

function RunsTab({ devUser }: AdminViewProps) {
  const { t } = useTranslation();
  const { agents } = useDirectory();
  const [status, setStatus] = useState<'all' | RunStatus>('all');
  const [agent, setAgent] = useState('all');
  const [range, setRange] = useState<Range>('all');
  const [requestStatus, setRequestStatus] = useState<'all' | (typeof REQUEST_STATUSES)[number]>('all');
  const [traceRun, setTraceRun] = useState<AdminRunView | null>(null);
  const overview = useApiResource((signal) => getAdminOverview({ devUser, signal }), [devUser], undefined, `admin:overview:${devUser}`);
  const runQuery = useMemo<AdminQuery>(() => ({
    status: status === 'all' ? undefined : status, agent_id: agent === 'all' ? undefined : agent, since: sinceOf(range),
  }), [status, agent, range]);
  const loadRuns = useCallback((cursor?: string, signal?: AbortSignal) =>
    listAdminRuns({ devUser, signal, query: { ...runQuery, cursor } }), [devUser, runQuery]);
  const runs = usePagedList(loadRuns, [loadRuns], `admin:runs:${devUser}:${status}:${agent}:${range}`);
  const requestQuery = useMemo<AdminQuery>(() => ({
    status: requestStatus === 'all' ? undefined : requestStatus, agent_id: agent === 'all' ? undefined : agent, since: sinceOf(range),
  }), [requestStatus, agent, range]);
  const loadRequests = useCallback((cursor?: string, signal?: AbortSignal) =>
    listAdminRequests({ devUser, signal, query: { ...requestQuery, cursor } }), [devUser, requestQuery]);
  const requests = usePagedList(loadRequests, [loadRequests], `admin:requests:${devUser}:${requestStatus}:${agent}:${range}`);

  const statusOptions: DropdownOption<'all' | RunStatus>[] = [{ value: 'all', label: t('admin.all') },
    ...RUN_STATUSES.map((item) => ({ value: item, label: item }))];
  const agentOptions: DropdownOption<string>[] = [{ value: 'all', label: t('admin.runs.allAgents') },
    ...agents.map((item) => ({ value: item.agent_id, label: item.name, sublabel: item.agent_id }))];
  const requestOptions: DropdownOption<'all' | (typeof REQUEST_STATUSES)[number]>[] = [{ value: 'all', label: t('admin.all') },
    ...REQUEST_STATUSES.map((item) => ({ value: item, label: item === 'failed' ? `${item} · ${t('admin.queue.deadLetter')}` : item }))];

  // Bố cục như mock: mỗi nhóm là một thẻ, tiêu đề và bộ lọc (có nhãn phía trên) nằm chung hàng đầu thẻ.
  const labeled = (label: string, control: React.ReactNode) => (
    <div className="flex flex-col gap-1 text-xs text-[var(--muted-foreground)]"><span>{label}</span>{control}</div>
  );
  const CARD = 'rounded-xl border border-[var(--border)] bg-[var(--background)] overflow-hidden';
  const CARD_HEAD = 'flex flex-wrap items-end gap-3 border-b border-[var(--border)] px-4 py-3';

  return (
    <div className="space-y-4">
      <section className={CARD} aria-label={t('admin.runs.title')}>
        <header className={CARD_HEAD}>
          <h2 className="mr-auto self-center text-sm font-semibold">{t('admin.runs.title')}</h2>
          {labeled(t('admin.runs.statusFilter'),
            <Dropdown<'all' | RunStatus> options={statusOptions} value={status} onChange={setStatus} showCheckmark aria-label={t('admin.runs.statusFilter')} />)}
          {labeled(t('admin.runs.agentFilter'),
            <Dropdown<string> options={agentOptions} value={agent} onChange={setAgent} showCheckmark aria-label={t('admin.runs.agentFilter')} />)}
          {labeled(t('admin.range.label'), <RangeFilter value={range} onChange={setRange} />)}
        </header>
        <p className="border-b border-[var(--border)] px-4 py-2 text-xs text-[var(--muted-foreground)]">
          {t('admin.runs.traceHint')}{overview.data && !overview.data.trace_links_enabled ? ` ${t('admin.runs.traceNotConfigured')}` : ''}
        </p>
        <ListState loading={runs.loading} error={runs.error} onRetry={runs.reload} columns={7} />
        {!runs.loading && !runs.error && (
          <Table bare label={t('admin.runs.title')} empty={runs.items.length === 0} headers={[
            t('admin.runs.columns.run'), t('admin.runs.columns.status'), t('admin.runs.columns.agent'),
            t('admin.runs.columns.initiator'), t('admin.runs.columns.failure'), t('admin.runs.columns.created'),
            t('admin.runs.columns.trace')]}>
            {runs.items.map((run) => (
              <tr key={run.run_id} className="cursor-pointer border-b border-[var(--border)] last:border-b-0 hover:bg-[var(--sidebar)]" onClick={() => setTraceRun(run)}>
                <td className={TD}>
                  <button type="button" className="underline decoration-dotted underline-offset-2 text-left hover:text-[var(--blue)]"
                    aria-label={t('admin.runs.viewSteps', { id: run.run_id })} onClick={() => setTraceRun(run)}>
                    <IdText value={run.run_id} />
                  </button>{run.parent_run_id && <div className="text-xs text-[var(--muted-foreground)]">↳ <IdText value={run.parent_run_id} /></div>}
                </td>
                <td className={TD}>
                  <span className={`badge mono ${STATUS_TONE_BADGE_CLASS[RUN_STATUS_TONE[run.status]]}`}>{run.status}</span>
                  {run.wait_reason && <span className="ml-1 text-xs text-[var(--muted-foreground)]">{run.wait_reason}</span>}
                </td>
                <td className={TD}><Mono value={run.agent_id} /></td>
                <td className={TD}><RefName refId={run.initiator_id} /></td>
                <td className={TD}><Mono value={run.failure_code} /></td>
                <td className={TD}>{formatTime(run.created_at)}</td>
                <td className={TD}>
                  {run.trace_url ? (
                    <a href={run.trace_url} target="_blank" rel="noopener noreferrer" className="underline hover:text-[var(--blue)]" onClick={(event) => event.stopPropagation()}>
                      {t('admin.runs.openTrace')}<span aria-hidden="true"> ↗</span>
                    </a>
                  ) : '—'}
                </td>
              </tr>
            ))}
          </Table>
        )}
        {!runs.error && <div className="border-t border-[var(--border)] empty:hidden"><LoadMore hasMore={runs.hasMore} loadingMore={runs.loadingMore} onLoadMore={() => void runs.loadMore()} /></div>}
      </section>
      <section className={CARD} aria-label={t('admin.queue.title')}>
        <header className={CARD_HEAD}>
          <h2 className="mr-auto self-center text-sm font-semibold">{t('admin.queue.title')}</h2>
          <Dropdown options={requestOptions} value={requestStatus} onChange={setRequestStatus} showCheckmark aria-label={t('admin.queue.statusFilter')} />
        </header>
        <ListState loading={requests.loading} error={requests.error} onRetry={requests.reload} columns={9} />
        {!requests.loading && !requests.error && (
          <Table bare label={t('admin.queue.title')} empty={requests.items.length === 0} headers={[
            t('admin.queue.columns.request'), t('admin.queue.columns.status'), t('admin.queue.columns.agent'),
            t('admin.queue.columns.requester'), t('admin.queue.columns.attempts'), t('admin.queue.columns.lease'),
            t('admin.queue.columns.nextAttempt'), t('admin.queue.columns.failure'), t('admin.queue.columns.created')]}>
            {requests.items.map((item) => (
              <Row key={item.request_id}>
                <td className={TD}><IdText value={item.request_id} /></td>
                <td className={TD}><span className={`badge mono ${item.status === 'failed' ? 'red' : item.status === 'active' ? 'blue' : ''}`}>{item.status}</span></td>
                <td className={TD}><Mono value={item.target_agent_id} /></td>
                <td className={TD}><RefName refId={item.requester_id} /></td>
                <td className={TD}>{item.attempts}</td>
                <td className={TD}>{formatTime(item.lease_expires_at)}</td>
                <td className={TD}>{formatTime(item.next_attempt_at)}</td>
                <td className={TD}><Mono value={item.failure_code} /></td>
                <td className={TD}>{formatTime(item.created_at)}</td>
              </Row>
            ))}
          </Table>
        )}
        {!requests.error && <div className="border-t border-[var(--border)] empty:hidden"><LoadMore hasMore={requests.hasMore} loadingMore={requests.loadingMore} onLoadMore={() => void requests.loadMore()} /></div>}
      </section>
      {traceRun && <AdminTraceDialog devUser={devUser} run={traceRun} onClose={() => setTraceRun(null)} />}
    </div>
  );
}

// --- Trace (kiểu Langfuse, Spec 062) ---

const TRACE_PAGE = 100;
type TraceRange = '24h' | '7d' | '14d';
type TraceState = 'ok' | 'error' | 'running';
const TRACE_STATE_BADGE: Record<TraceState, StatusTone> = { ok: 'done', error: 'blocked', running: 'waiting' };

/** Danh sách trace (đọc từ LangSmith qua backend) và màn chi tiết một trace: cây/dòng thời gian bên trái, chi tiết bước bên phải. */
function TraceTab({ devUser }: AdminViewProps) {
  const { t, i18n } = useTranslation();
  const { agents } = useDirectory();
  const [state, setState] = useState<'all' | TraceState>('all');
  const [agent, setAgent] = useState('all');
  const [range, setRange] = useState<TraceRange>('7d');
  const [open, setOpen] = useState<TraceHead | null>(null);
  const [shownCount, setShownCount] = useState(TRACE_PAGE);
  const [view, setView] = useState<'overview' | 'list'>('overview');
  const data = useApiResource((signal) => getAdminTraces({ range }, { devUser, signal }), [devUser, range], undefined, `admin:traces:${devUser}:${range}`);

  if (open) return <TraceExplorer devUser={devUser} run={open} onBack={() => setOpen(null)} />;

  const stateOptions: DropdownOption<'all' | TraceState>[] = [{ value: 'all', label: t('admin.all') },
    ...(['ok', 'error', 'running'] as const).map((item) => ({ value: item, label: t(`traceTab.state.${item}`) }))];
  const agentOptions: DropdownOption<string>[] = [{ value: 'all', label: t('admin.runs.allAgents') },
    ...agents.map((item) => ({ value: item.agent_id, label: item.name, sublabel: item.agent_id }))];
  const rangeOptions: DropdownOption<TraceRange>[] = (['24h', '7d', '14d'] as const).map((item) => ({ value: item, label: t(`traceTab.monitor.range.${item}`) }));
  const labeled = (label: string, control: React.ReactNode) => (
    <div className="flex flex-col gap-1 text-xs text-[var(--muted-foreground)]"><span>{label}</span>{control}</div>
  );
  const latency = (ms: number | null | undefined) => (ms == null ? '—' : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`);

  const switcher = (
    <div role="tablist" aria-label={t('traceTab.views')} className="flex gap-5 border-b border-[var(--border)] text-sm">
      {(['overview', 'list'] as const).map((item) => (
        <button key={item} type="button" role="tab" aria-selected={view === item} onClick={() => setView(item)}
          className={`-mb-px border-b-2 px-0.5 pb-2 ${view === item ? 'border-[var(--blue)] text-[var(--blue)]' : 'border-transparent text-[var(--muted-foreground)] hover:text-[var(--foreground)]'}`}>
          {t(`traceTab.view_${item}`)}
        </button>
      ))}
    </div>
  );
  if (view === 'overview') {
    return <div className="space-y-4">{switcher}<RunMonitoring devUser={devUser} /></div>;
  }

  const filtered = (data.data?.traces ?? []).filter((row) => (state === 'all' || row.state === state) && (agent === 'all' || row.agent_id === agent));
  const rows = filtered.slice(0, shownCount);
  return (
    <div className="space-y-4">
    {switcher}
    <section className="overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--background)]" aria-label={t('traceTab.title')}>
      <header className="flex flex-wrap items-end gap-3 border-b border-[var(--border)] px-4 py-3">
        <h2 className="mr-auto self-center text-sm font-semibold">{t('traceTab.title')}</h2>
        {labeled(t('traceTab.stateFilter'), <Dropdown<'all' | TraceState> options={stateOptions} value={state} onChange={setState} showCheckmark aria-label={t('traceTab.stateFilter')} />)}
        {labeled(t('admin.runs.agentFilter'), <Dropdown<string> options={agentOptions} value={agent} onChange={setAgent} showCheckmark aria-label={t('admin.runs.agentFilter')} />)}
        {labeled(t('traceTab.monitor.timeRange'), <Dropdown<TraceRange> options={rangeOptions} value={range} onChange={setRange} showCheckmark aria-label={t('traceTab.monitor.timeRange')} />)}
      </header>
      <p className="border-b border-[var(--border)] px-4 py-2 text-xs text-[var(--muted-foreground)]">{t('traceTab.hint')}</p>
      <div className="px-4 py-3 empty:hidden">
        <LangSmithStates state={data.data?.state} errorType={data.data?.error_type} loading={data.loading} error={data.error} onRetry={data.reload}>
          {() => (<div role="status" className="space-y-1 text-xs text-[var(--muted-foreground)]">
            <p>{t('traceTab.counts', { total: data.data?.total ?? 0, matched: data.data?.matched ?? 0, shown: rows.length, filtered: filtered.length })}</p>
            {data.data?.truncated ? <p className="text-[var(--amber)]">{t('traceTab.monitor.truncated')}</p> : null}
          </div>)}
        </LangSmithStates>
      </div>
      {data.data?.state === 'ok' && (
        <Table bare label={t('traceTab.title')} empty={rows.length === 0} headers={[
          t('traceTab.columns.time'), t('traceTab.columns.name'), t('traceTab.columns.user'), t('traceTab.columns.status'),
          t('traceTab.columns.latency'), t('traceTab.columns.tokens'), t('traceTab.columns.cost'), t('traceTab.columns.id')]}>
          {rows.map((row) => {
            const head: TraceHead | null = row.run_id && row.agent_id && row.run_status
              ? { run_id: row.run_id, agent_id: row.agent_id, initiator_id: row.initiator_id, created_at: row.started_at, status: row.run_status, trace_url: row.trace_url }
              : null;
            return (
              <tr key={row.trace_id} className={`border-b border-[var(--border)] last:border-b-0 ${head ? 'cursor-pointer hover:bg-[var(--sidebar)]' : ''}`} onClick={head ? () => setOpen(head) : undefined}>
                <td className={TD}>{formatTime(row.started_at)}</td>
                <td className={TD}>
                  {head ? (
                    <button type="button" className="text-left underline decoration-dotted underline-offset-2 hover:text-[var(--blue)]"
                      aria-label={t('traceTab.open', { id: head.run_id })} onClick={() => setOpen(head)}><Mono value={head.agent_id} /></button>
                  ) : row.trace_url ? (
                    <a href={row.trace_url} target="_blank" rel="noopener noreferrer" className="underline decoration-dotted underline-offset-2 hover:text-[var(--blue)]"
                      aria-label={t('traceTab.openExternal', { name: row.name })}><Mono value={row.name || row.trace_id} /> ↗</a>
                  ) : <Mono value={row.name || row.trace_id} />}
                </td>
                <td className={TD}>{row.initiator_id ? <RefName refId={row.initiator_id} /> : '—'}</td>
                <td className={TD}><span className={`badge mono ${STATUS_TONE_BADGE_CLASS[TRACE_STATE_BADGE[row.state]]}`}>{t(`traceTab.state.${row.state}`)}</span></td>
                <td className={`${TD} tabular-nums`}>{latency(row.duration_ms)}</td>
                <td className={`${TD} tabular-nums`}>{row.total_tokens.toLocaleString(i18n.language)}</td>
                <td className={`${TD} tabular-nums`}>{row.total_cost_usd == null ? '—' : `$${row.total_cost_usd.toLocaleString(i18n.language, { maximumFractionDigits: 4 })}`}</td>
                <td className={TD}><IdText value={row.run_id ?? row.trace_id} /></td>
              </tr>
            );
          })}
        </Table>
      )}
      {data.data?.state === 'ok' && <div className="border-t border-[var(--border)] empty:hidden">
        <LoadMore hasMore={filtered.length > rows.length} loadingMore={false} onLoadMore={() => setShownCount((count) => count + TRACE_PAGE)} /></div>}
    </section>
    </div>
  );
}

// --- Phê duyệt ---

type ApprovalKind = 'effect' | 'assignment' | 'step';
type ApprovalState = 'pending' | 'expired' | 'approved' | 'rejected' | 'superseded';
const STATE_TONE: Record<ApprovalState, string> = { pending: 'amber', expired: 'red', approved: 'green', rejected: 'red', superseded: '' };

function ApprovalsTab({ devUser }: AdminViewProps) {
  const { t } = useTranslation();
  const [kind, setKind] = useState<'all' | ApprovalKind>('all');
  const [state, setState] = useState<'all' | ApprovalState>('all');
  const load = useCallback((cursor?: string, signal?: AbortSignal) => listAdminApprovals({
    devUser, signal, query: { kind: kind === 'all' ? undefined : kind, state: state === 'all' ? undefined : state, cursor },
  }), [devUser, kind, state]);
  const approvals = usePagedList(load, [load], `admin:approvals:${devUser}:${kind}:${state}`);
  const kindOptions: DropdownOption<'all' | ApprovalKind>[] = [{ value: 'all', label: t('admin.all') },
    ...(['effect', 'assignment', 'step'] as const).map((item) => ({ value: item, label: t(`approval.kind.${item}`) }))];
  const stateOptions: DropdownOption<'all' | ApprovalState>[] = [{ value: 'all', label: t('admin.all') },
    ...(['pending', 'expired', 'approved', 'rejected', 'superseded'] as const).map((item) => ({ value: item, label: t(`admin.approvals.state.${item}`) }))];
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2.5">
        <Dropdown options={kindOptions} value={kind} onChange={setKind} showCheckmark aria-label={t('admin.approvals.kindFilter')} />
        <Dropdown options={stateOptions} value={state} onChange={setState} showCheckmark aria-label={t('admin.approvals.stateFilter')} />
      </div>
      <ListState loading={approvals.loading} error={approvals.error} onRetry={approvals.reload} columns={8} />
      {!approvals.loading && !approvals.error && (
        <Table label={t('admin.tabs.approvals')} empty={approvals.items.length === 0} headers={[
          t('admin.approvals.columns.proposal'), t('admin.approvals.columns.kind'), t('admin.approvals.columns.action'),
          t('admin.approvals.columns.state'), t('admin.approvals.columns.approver'), t('admin.approvals.columns.decision'),
          t('admin.approvals.columns.expires'), t('admin.approvals.columns.created')]}>
          {approvals.items.map((item) => (
            <Row key={`${item.proposal_id}:${item.revision}`}>
              <td className={TD}><Mono value={item.proposal_id} /> <span className="text-xs text-[var(--muted-foreground)]">rev {item.revision}</span></td>
              <td className={TD}>{t(`approval.kind.${item.kind}`)}</td>
              <td className={TD}><Mono value={item.action} /></td>
              <td className={TD}><span className={`badge ${STATE_TONE[item.state]}`}>{t(`admin.approvals.state.${item.state}`)}</span></td>
              <td className={TD}><RefName refId={item.approver_ref} /></td>
              <td className={TD}>
                {item.decision ? (
                  <span className="space-y-0.5 block">
                    <span className="block">{t(`admin.approvals.choice.${item.decision.choice}`)}</span>
                    <RefName refId={item.decision.actor_id} />
                    <span className="block text-xs text-[var(--muted-foreground)]">{formatTime(item.decision.decided_at)}</span>
                  </span>
                ) : t('admin.approvals.noDecision')}
              </td>
              <td className={TD}>{formatTime(item.expires_at)}</td>
              <td className={TD}>{formatTime(item.created_at)}</td>
            </Row>
          ))}
        </Table>
      )}
      {!approvals.error && <LoadMore hasMore={approvals.hasMore} loadingMore={approvals.loadingMore} onLoadMore={() => void approvals.loadMore()} />}
    </div>
  );
}

// --- Kết nối (MCP) ---

const REACHABILITY_TONE: Record<string, string> = { reachable: 'green', unreachable: 'red', blocked: 'red', misconfigured: 'amber', not_checked: '' };
const DRIFT_TONE: Record<string, string> = { in_sync: 'green', drift: 'red', unknown: 'amber' };

function ConnectorsTab({ devUser }: AdminViewProps) {
  const { t } = useTranslation();
  const connectors = useApiResource((signal) => getAdminConnectors({ devUser, signal }), [devUser], undefined, `admin:connectors:${devUser}`);
  if (connectors.error) return <ApiErrorBanner error={connectors.error} onRetry={connectors.reload} />;
  if (connectors.loading || !connectors.data) return <LoadingRegion loading label={t('admin.loading')} />;
  const { servers, tools, recent_calls: calls } = connectors.data;
  const c = (key: string) => t(`admin.connectors.columns.${key}`);
  return (
    <div className="space-y-5">
      <p className="text-xs text-[var(--muted-foreground)]">{t('admin.connectors.checkedNote')}</p>
      <section className="space-y-2" aria-label={t('admin.connectors.servers')}>
        <h2 className="text-sm font-semibold">{t('admin.connectors.servers')}</h2>
        {servers.length === 0 ? <p className="text-xs text-[var(--muted-foreground)]">{t('admin.connectors.noServers')}</p> : (
          <Table label={t('admin.connectors.servers')} empty={false} headers={[c('origin'), c('serverRef'), c('allowlisted'), c('reachability'),
            c('error'), c('latency'), c('checkedAt')]}>
            {servers.map((server) => (
              <Row key={`${server.origin}:${server.server_ref}`}>
                <td className={TD}><Mono value={server.origin} /></td>
                <td className={TD}><Mono value={server.server_ref} /></td>
                <td className={TD}>{t(server.allowlisted ? 'admin.connectors.yes' : 'admin.connectors.no')}</td>
                <td className={TD}><span className={`badge ${REACHABILITY_TONE[server.reachability]}`}>{t(`admin.connectors.reachability.${server.reachability}`)}</span></td>
                <td className={TD}><Mono value={server.error_code} /></td>
                <td className={TD}>{server.latency_ms === null || server.latency_ms === undefined ? '—' : `${server.latency_ms} ms`}</td>
                <td className={TD}>{formatTime(server.checked_at)}{server.cached && <span className="block text-xs text-[var(--muted-foreground)]">{t('admin.connectors.cached')}</span>}</td>
              </Row>
            ))}
          </Table>
        )}
      </section>
      <section className="space-y-2" aria-label={t('admin.connectors.tools')}>
        <h2 className="text-sm font-semibold">{t('admin.connectors.tools')}</h2>
        {tools.length === 0 ? <p className="text-xs text-[var(--muted-foreground)]">{t('admin.connectors.noTools')}</p> : (
          <Table label={t('admin.connectors.tools')} empty={false} headers={[c('tool'), c('tier'), c('remoteTool'), c('digest'), c('drift'), c('agents'), c('limits')]}>
            {tools.map((tool) => (
              <Row key={tool.tool_id}>
                <td className={TD}><Mono value={tool.tool_id} /></td>
                <td className={TD}><span className={`badge ${tool.risk_tier === 'W' || tool.risk_tier === 'X' ? 'red' : ''}`}>{tool.risk_tier}</span></td>
                <td className={TD}><Mono value={tool.remote_tool} /></td>
                <td className={TD} title={tool.input_schema_digest ?? undefined}><Mono value={tool.input_schema_digest ? tool.input_schema_digest.slice(0, 16) : null} /></td>
                <td className={TD}>
                  <span className={`badge ${DRIFT_TONE[tool.drift]}`}>{t(`admin.connectors.drift.${tool.drift}`)}</span>
                  {tool.drift_reason && <span className="block text-xs text-[var(--muted-foreground)]">{t(`admin.connectors.driftReason.${tool.drift_reason}`)}</span>}
                </td>
                <td className={TD}><span className="flex flex-wrap gap-1">{tool.bound_agents.map((agent) => <span key={agent} className="badge mono">{agent}</span>)}</span></td>
                <td className={TD}>
                  {tool.limits ? (
                    <span className="mono text-xs" title={(tool.limits.custom ?? []).join(', ') || undefined}>
                      {tool.limits.max_output_chars} · {tool.limits.max_response_bytes} B · {tool.limits.timeout_seconds}s
                    </span>
                  ) : <Mono value={null} />}
                </td>
              </Row>
            ))}
          </Table>
        )}
      </section>
      <section className="space-y-2" aria-label={t('admin.connectors.calls')}>
        <h2 className="text-sm font-semibold">{t('admin.connectors.calls')}</h2>
        {calls.length === 0 ? <p className="text-xs text-[var(--muted-foreground)]">{t('admin.connectors.noCalls')}</p> : (
          <Table label={t('admin.connectors.calls')} empty={false} headers={[c('time'), c('requester'), c('agent'), c('tool'), c('result'), c('duration')]}>
            {calls.map((call) => (
              <Row key={call.sequence}>
                <td className={TD}>{formatTime(call.created_at)}</td>
                <td className={TD}><RefName refId={call.requester_id} /></td>
                <td className={TD}><Mono value={call.agent_id} /></td>
                <td className={TD}><Mono value={call.tool_id} /></td>
                <td className={TD}><span className={`badge mono ${call.result === 'ok' ? 'green' : 'red'}`}>{call.result ?? call.decision}</span></td>
                <td className={TD}>{call.duration_ms === null || call.duration_ms === undefined ? '—' : `${call.duration_ms} ms`}</td>
              </Row>
            ))}
          </Table>
        )}
      </section>
    </div>
  );
}

// --- Audit ---

function AuditTab({ devUser }: AdminViewProps) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState({ action: '', actor: '' });
  const [filters, setFilters] = useState({ action: '', actor: '' });
  const [decision, setDecision] = useState<'all' | 'allow' | 'deny'>('all');
  const [range, setRange] = useState<Range>('all');
  const load = useCallback((cursor?: string, signal?: AbortSignal) => listAdminAudit({
    devUser, signal, query: {
      action: filters.action.trim() || undefined, actor_id: filters.actor.trim() || undefined,
      decision: decision === 'all' ? undefined : decision, since: sinceOf(range), cursor,
    },
  }), [devUser, filters, decision, range]);
  const audit = usePagedList(load, [load], `admin:audit:${devUser}:${JSON.stringify(filters)}:${decision}:${range}`);
  const decisionOptions: DropdownOption<'all' | 'allow' | 'deny'>[] = [
    { value: 'all', label: t('admin.all') }, { value: 'allow', label: 'allow' }, { value: 'deny', label: 'deny' }];
  const input = 'h-[var(--control-height)] px-3 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--background)] text-xs min-w-[180px]';
  return (
    <div className="space-y-3">
      <form className="flex flex-wrap items-end gap-2.5" onSubmit={(event) => { event.preventDefault(); setFilters(draft); }}>
        <label className="text-xs text-[var(--muted-foreground)] flex flex-col gap-1">
          {t('admin.audit.action')}
          <input className={input} value={draft.action} placeholder={t('admin.audit.actionPlaceholder')}
            onChange={(event) => setDraft({ ...draft, action: event.target.value })} />
        </label>
        <label className="text-xs text-[var(--muted-foreground)] flex flex-col gap-1">
          {t('admin.audit.actor')}
          <input className={input} value={draft.actor} placeholder={t('admin.audit.actorPlaceholder')}
            onChange={(event) => setDraft({ ...draft, actor: event.target.value })} />
        </label>
        <Dropdown options={decisionOptions} value={decision} onChange={setDecision} showCheckmark aria-label={t('admin.audit.decisionFilter')} />
        <RangeFilter value={range} onChange={setRange} />
        <button type="submit" className="btn">{t('admin.audit.search')}</button>
      </form>
      <ListState loading={audit.loading} error={audit.error} onRetry={audit.reload} columns={7} />
      {!audit.loading && !audit.error && (
        <Table label={t('admin.tabs.audit')} empty={audit.items.length === 0} headers={[
          t('admin.audit.columns.time'), t('admin.audit.columns.event'), t('admin.audit.columns.actor'), t('admin.audit.columns.agent'),
          t('admin.audit.columns.resource'), t('admin.audit.columns.decision'), t('admin.audit.columns.reason')]}>
          {audit.items.map((item) => (
            <Row key={item.event_id}>
              <td className={TD}>{formatTime(item.created_at)}</td>
              <td className={TD}><Mono value={item.event} /></td>
              <td className={TD}><Mono value={item.actor_id} /></td>
              <td className={TD}><Mono value={item.agent_id} /></td>
              <td className={TD}><Mono value={`${item.resource_type}:${item.resource_id}`} /></td>
              <td className={TD}><span className={`badge mono ${item.decision === 'deny' ? 'red' : 'green'}`}>{item.decision}</span></td>
              <td className={TD}><Mono value={item.reason_code} /></td>
            </Row>
          ))}
        </Table>
      )}
      {!audit.error && <LoadMore hasMore={audit.hasMore} loadingMore={audit.loadingMore} onLoadMore={() => void audit.loadMore()} />}
    </div>
  );
}

// --- Template ---

const CHANGE_TONE: Record<string, string> = { added: 'green', removed: 'red', changed: 'amber' };

function TemplateDiff({ devUser, fromVersion, toVersion }: AdminViewProps & { fromVersion: number; toVersion: number }) {
  const { t } = useTranslation();
  const diff = useApiResource((signal) => getAdminTemplateDiff(fromVersion, toVersion, { devUser, signal }), [devUser, fromVersion, toVersion], undefined, `admin:template-diff:${devUser}:${fromVersion}:${toVersion}`);
  if (diff.error) return <ApiErrorBanner error={diff.error} onRetry={diff.reload} />;
  if (diff.loading || !diff.data) return <LoadingRegion loading label={t('admin.loading')} />;
  if (diff.data.files.length === 0) return <p className="text-xs text-[var(--muted-foreground)]">{t('admin.template.noChanges')}</p>;
  return (
    <ul className="space-y-2" aria-label={t('admin.template.diff')}>
      {diff.data.files.map((file) => (
        <li key={file.file} className="rounded-lg border border-[var(--border)] p-3 text-xs space-y-1">
          <div className="flex items-center gap-2">
            <span className={`badge ${CHANGE_TONE[file.change]}`}>{t(`admin.template.change.${file.change}`)}</span>
            <strong className="mono">{file.file}</strong>
          </div>
          {file.fields.length > 0 && (
            <ul className="pl-4 space-y-0.5">
              {file.fields.map((field) => (
                <li key={field.path} className="flex items-center gap-2">
                  <span className={`badge ${CHANGE_TONE[field.change]}`}>{t(`admin.template.change.${field.change}`)}</span>
                  <span className="mono break-all">{field.path}</span>
                </li>
              ))}
            </ul>
          )}
        </li>
      ))}
    </ul>
  );
}

function TemplateTab({ devUser }: AdminViewProps) {
  const { t } = useTranslation();
  const load = useCallback((cursor?: string, signal?: AbortSignal) =>
    listAdminTemplateVersions({ devUser, signal, query: { cursor } }), [devUser]);
  const versions = usePagedList(load, [load], `admin:template-versions:${devUser}`);
  const numbers = versions.items.map((item) => item.version);
  const [from, setFrom] = useState<number | null>(null);
  const [to, setTo] = useState<number | null>(null);
  const toVersion = to ?? numbers[0] ?? null;
  const fromVersion = from ?? numbers[1] ?? numbers[0] ?? null;
  const options: DropdownOption<string>[] = numbers.map((value) => ({ value: String(value), label: `v${value}` }));
  const c = (key: string) => t(`admin.template.columns.${key}`);
  return (
    <div className="space-y-5">
      <section className="space-y-2" aria-label={t('admin.template.versions')}>
        <h2 className="text-sm font-semibold">{t('admin.template.versions')}</h2>
        <ListState loading={versions.loading} error={versions.error} onRetry={versions.reload} columns={4} />
        {!versions.loading && !versions.error && (
          <Table label={t('admin.template.versions')} empty={versions.items.length === 0} headers={[c('version'), c('digest'), c('createdBy'), c('createdAt')]}>
            {versions.items.map((item) => (
              <Row key={item.version}>
                <td className={TD}>v{item.version} {item.current && <span className="badge green">{t('admin.template.current')}</span>}</td>
                <td className={TD} title={item.digest}><Mono value={item.digest.slice(0, 23)} /></td>
                <td className={TD}><Mono value={item.created_by} /></td>
                <td className={TD}>{formatTime(item.created_at)}</td>
              </Row>
            ))}
          </Table>
        )}
        {!versions.error && <LoadMore hasMore={versions.hasMore} loadingMore={versions.loadingMore} onLoadMore={() => void versions.loadMore()} />}
      </section>
      {fromVersion !== null && toVersion !== null && (
        <section className="space-y-2" aria-label={t('admin.template.diff')}>
          <h2 className="text-sm font-semibold">{t('admin.template.diff')}</h2>
          <div className="flex flex-wrap items-center gap-2.5">
            <Dropdown<string> options={options} value={String(fromVersion)} onChange={(value) => setFrom(Number(value))} showCheckmark aria-label={t('admin.template.from')} />
            <span aria-hidden="true">→</span>
            <Dropdown<string> options={options} value={String(toVersion)} onChange={(value) => setTo(Number(value))} showCheckmark aria-label={t('admin.template.to')} />
          </div>
          <p className="text-xs text-[var(--muted-foreground)]">{t('admin.template.diffNote')}</p>
          <TemplateDiff devUser={devUser} fromVersion={fromVersion} toVersion={toVersion} />
        </section>
      )}
    </div>
  );
}

// --- Role & quyền (Spec 056) ---

type RolePermissionDraft = { action: RoleAction; resource: string };

interface RoleDraft {
  roleId: string;
  title: string;
  responsibilities: string;
  reportsTo: string | null;
  permissions: RolePermissionDraft[];
}

const RESOURCE_PATTERN = /^(self|(agent|corpus|role|tool|org):[a-z0-9][a-z0-9_-]{0,62})$/;
const SLUG_PATTERN = /^[a-z0-9][a-z0-9-]{0,62}$/;

function draftOf(role: RoleView): RoleDraft {
  return {
    roleId: role.role_id, title: role.title, responsibilities: role.responsibilities ?? '',
    reportsTo: role.reports_to ?? null,
    permissions: (role.permissions ?? []).map((p) => ({ action: p.action, resource: p.resource })),
  };
}

function draftIssues(draft: RoleDraft, creating: boolean): string[] {
  const { t } = useTranslation();
  const issues: string[] = [];
  if (!draft.title.trim()) issues.push(t('admin.roles.titleRequired'));
  if (creating && !SLUG_PATTERN.test(draft.roleId)) issues.push(t('admin.roles.roleIdHint'));
  for (const permission of draft.permissions) {
    if (!ROLE_ACTIONS[permission.action] || !RESOURCE_PATTERN.test(permission.resource)) {
      issues.push(t('admin.roles.resourceInvalid'));
      break;
    }
  }
  return issues;
}

function toRoleApiError(cause: unknown): ApiError {
  return cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });
}

/** Form tạo/sửa role: quyền expire về server (validate Template + tạo version mới), FE chỉ chặn lỗi hiển nhiên. */
function RoleFormModal({ devUser, creating, initial, roleOptions, templateVersion, propose, onClose, onSaved, onProposed }: {
  devUser: string;
  creating: boolean;
  initial: RoleDraft;
  roleOptions: DropdownOption<string>[];
  templateVersion: number;
  /** Spec 058: không có `role.manage` → lưu thành yêu cầu gửi admin duyệt. */
  propose: boolean;
  onClose: () => void;
  onSaved: (version: number) => void;
  onProposed: () => void;
}) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState<RoleDraft>(initial);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const issues = draftIssues(draft, creating);
  const patch = (changes: Partial<RoleDraft>) => setDraft((current) => ({ ...current, ...changes }));
  const save = async () => {
    setBusy(true);
    setError(null);
    const command = {
      title: draft.title.trim(), responsibilities: draft.responsibilities,
      reports_to: draft.reportsTo || null, permissions: draft.permissions,
      expected_template_version: templateVersion,
    };
    try {
      if (propose) {
        await createTemplateChange({
          operation: creating ? 'role.create' : 'role.update', target: draft.roleId,
          body: creating ? { role_id: draft.roleId, ...command } : command, summary: reason.trim(),
        }, { devUser });
        onProposed();
        return;
      }
      const receipt = creating
        ? await createAdminRole({ role_id: draft.roleId, ...command }, { devUser })
        : await updateAdminRole(draft.roleId, command, { devUser });
      onSaved(receipt.template_version);
    } catch (cause) {
      setError(toRoleApiError(cause));
      setBusy(false);
    }
  };
  const actionOptions: DropdownOption<string>[] = Object.keys(ROLE_ACTIONS).map((value) => ({ value, label: value }));
  const input = 'h-[var(--control-height)] px-3 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--background)] text-xs w-full';
  return (
    <Modal isOpen onClose={onClose} size="lg"
      title={creating ? t('admin.roles.formTitleCreate') : t('admin.roles.formTitleEdit', { role: draft.roleId })}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('admin.roles.cancel')}</button>
          <button type="button" className="btn primary" disabled={busy || issues.length > 0 || (propose && !reason.trim())}
            onClick={() => void save()}>
            {propose
              ? (busy ? t('admin.roles.submitting') : t('admin.roles.submit'))
              : (busy ? t('admin.roles.saving') : t('admin.roles.save'))}
          </button>
        </>
      )}>
      <div className="space-y-3 text-xs">
        <div className="grid gap-3 md:grid-cols-2">
          <div className="flex flex-col gap-1">
            <label className="flex flex-col gap-1" htmlFor="cai-role-id">
              {t('admin.roles.roleId')}
              <input id="cai-role-id" className={`${input} mono`} value={draft.roleId} disabled={!creating}
                onChange={(event) => patch({ roleId: event.target.value.trim() })} />
            </label>
            <span className="text-xs text-[var(--muted-foreground)]">{t('admin.roles.roleIdHint')}</span>
          </div>
          <label className="flex flex-col gap-1">
            {t('admin.roles.fieldTitle')}
            <input className={input} value={draft.title} onChange={(event) => patch({ title: event.target.value })} />
          </label>
          <label className="flex flex-col gap-1">
            {t('admin.roles.reportsTo')}
            <Dropdown<string> options={[{ value: '', label: t('admin.roles.reportsToNone') }, ...roleOptions]}
              value={draft.reportsTo ?? ''} onChange={(value) => patch({ reportsTo: value || null })}
              showCheckmark aria-label={t('admin.roles.reportsTo')} />
          </label>
          <label className="flex flex-col gap-1 md:col-span-2">
            {t('admin.roles.responsibilities')}
            <textarea className={`${input} h-16 resize-y`} value={draft.responsibilities}
              onChange={(event) => patch({ responsibilities: event.target.value })} />
          </label>
        </div>
        <fieldset className="space-y-2">
          <legend className="text-sm font-semibold">{t('admin.roles.permissions')}</legend>
          {draft.permissions.map((permission, index) => (
            <div key={index} className="flex flex-wrap items-center gap-2">
              <Dropdown<string> options={actionOptions} value={permission.action} showCheckmark width="auto"
                aria-label={`${t('admin.roles.action')} ${index + 1}`}
                onChange={(action) => patch({ permissions: draft.permissions.map((item, i) => i === index ? { ...item, action: action as RoleAction } : item) })} />
              <input className={`${input} mono min-w-[220px] flex-1`} value={permission.resource} aria-label={`${t('admin.roles.resource')} ${index + 1}`}
                placeholder="agent:… / role:… / corpus:… / tool:… / org:…"
                onChange={(event) => patch({ permissions: draft.permissions.map((item, i) => i === index ? { ...item, resource: event.target.value.trim() } : item) })} />
              {(ROLE_ACTIONS[permission.action] ?? []).length > 0 && (
                <span className="text-xs text-[var(--muted-foreground)]">
                  {t('admin.roles.resourceHint', { prefixes: ROLE_ACTIONS[permission.action].join(', ') })}
                </span>
              )}
              <button type="button" className="btn ghost" aria-label={`${t('admin.roles.removePermission')} ${index + 1}`}
                onClick={() => patch({ permissions: draft.permissions.filter((_, i) => i !== index) })}>✕</button>
            </div>
          ))}
          <button type="button" className="btn ghost"
            onClick={() => patch({ permissions: [...draft.permissions, { action: 'agent.read', resource: `agent:` }] })}>
            + {t('admin.roles.addPermission')}
          </button>
        </fieldset>
        {propose && (
          <label className="flex flex-col gap-1">
            {t('admin.roles.reason')}
            <textarea className={`${input} h-14 resize-y`} value={reason} onChange={(event) => setReason(event.target.value)} />
          </label>
        )}
        {propose && !reason.trim() && <p className="text-[var(--muted-foreground)]">{t('admin.roles.reasonRequired')}</p>}
        {issues.length > 0 && (
          <ul className="space-y-0.5 text-xs text-[var(--amber)]" role="note">
            {issues.map((issue) => <li key={issue}>{issue}</li>)}
          </ul>
        )}
        {error && <ApiErrorBanner error={error} />}
      </div>
    </Modal>
  );
}

function RoleDeleteDialog({ devUser, role, templateVersion, propose, onClose, onDeleted, onProposed }: {
  devUser: string; role: RoleView; templateVersion: number; propose: boolean; onClose: () => void;
  onDeleted: (version: number) => void; onProposed: () => void;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [reason, setReason] = useState('');
  const remove = async () => {
    setBusy(true);
    setError(null);
    try {
      if (propose) {
        await createTemplateChange({
          operation: 'role.delete', target: role.role_id, body: { expected_template_version: templateVersion }, summary: reason.trim(),
        }, { devUser });
        onProposed();
        return;
      }
      const receipt = await deleteAdminRole(role.role_id, templateVersion, { devUser });
      onDeleted(receipt.template_version);
    } catch (cause) {
      setError(toRoleApiError(cause));
      setBusy(false);
    }
  };
  return (
    <Modal isOpen onClose={onClose} size="sm"
      title={t('admin.roles.deleteTitle', { role: role.role_id })}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('admin.roles.cancel')}</button>
          <button type="button" className="btn primary" disabled={busy || (propose && !reason.trim())} onClick={() => void remove()}>
            {propose
              ? (busy ? t('admin.roles.submitting') : t('admin.roles.submit'))
              : (busy ? t('admin.roles.saving') : t('admin.roles.deleteConfirm'))}
          </button>
        </>
      )}>
      <p className="text-sm">{t(propose ? 'admin.roles.deleteProposeBody' : 'admin.roles.deleteBody')}</p>
      {propose && (
        <label className="mt-3 flex flex-col gap-1 text-xs">
          {t('admin.roles.reason')}
          <textarea className="h-14 w-full resize-y rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--background)] px-3 py-2 text-xs"
            value={reason} onChange={(event) => setReason(event.target.value)} />
        </label>
      )}
      {propose && !reason.trim() && <p className="mt-1 text-xs text-[var(--muted-foreground)]">{t('admin.roles.reasonRequired')}</p>}
      {error && <div className="mt-2"><ApiErrorBanner error={error} /></div>}
    </Modal>
  );
}

function RolesTab({ devUser }: AdminViewProps) {
  const { t } = useTranslation();
  const roles = useApiResource((signal) => getAdminRoles({ devUser, signal }), [devUser], undefined, `admin:roles:${devUser}`);
  const [editing, setEditing] = useState<{ creating: boolean; draft: RoleDraft } | null>(null);
  const [deleting, setDeleting] = useState<RoleView | null>(null);
  const [savedVersion, setSavedVersion] = useState<number | null>(null);
  const [proposed, setProposed] = useState(false);
  if (roles.error) return <ApiErrorBanner error={roles.error} onRetry={roles.reload} />;
  if (roles.loading || !roles.data) return <LoadingRegion loading label={t('admin.loading')} />;
  const view = roles.data;
  const roleList = view.roles ?? [];
  const roleOptions: DropdownOption<string>[] = roleList.map((role) => ({
    value: role.role_id, label: `${role.title} · ${role.role_id}`,
  }));
  // Spec 058: không có `role.manage` mà có `template.propose` → mọi thao tác thành yêu cầu gửi admin duyệt.
  const propose = TEMPLATE_CHANGE_REQUESTS_UI && !view.can_manage && Boolean(view.can_propose);
  const editable = view.can_manage || propose;
  const onSaved = (version: number) => {
    setEditing(null);
    setDeleting(null);
    setProposed(false);
    setSavedVersion(version);
    roles.reload();
  };
  const onProposed = () => {
    setEditing(null);
    setDeleting(null);
    setSavedVersion(null);
    setProposed(true);
  };
  return (
    <div className="space-y-3">
      <p className="text-xs text-[var(--muted-foreground)]">{t('admin.roles.note')}</p>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-[var(--muted-foreground)]">
          {view.can_manage ? t('admin.roles.manageOn') : propose ? t('admin.roles.proposeOnly') : t('admin.roles.manageOff')}
        </p>
        {editable && (
          <button type="button" className="btn primary"
            onClick={() => setEditing({ creating: true, draft: { roleId: '', title: '', responsibilities: '', reportsTo: null, permissions: [] } })}>
            + {t('admin.roles.create')}
          </button>
        )}
      </div>
      {savedVersion !== null && (
        <p className="text-xs text-[var(--green)]" role="status">{t('admin.roles.saved', { version: savedVersion })}</p>
      )}
      {proposed && <p className="text-xs text-[var(--green)]" role="status">{t('admin.roles.submitted')}</p>}
      <Table label={t('admin.roles.title')} empty={roleList.length === 0} headers={[
        t('admin.roles.columns.role'), t('admin.roles.columns.title'), t('admin.roles.columns.reportsTo'),
        t('admin.roles.columns.permissions'), ...(editable ? [t('admin.roles.columns.actions')] : []),
      ]}>
        {roleList.map((role) => (
          <Row key={role.role_id}>
            {/* Id role ngắn: giữ một dòng, không để `Mono` (break-all) bẻ giữa chữ. */}
            <td className={`${TD} whitespace-nowrap`}><span className="mono">{role.role_id}</span></td>
            <td className={TD}>
              {role.title}
              {role.responsibilities && <div className="text-xs text-[var(--muted-foreground)]">{role.responsibilities}</div>}
            </td>
            <td className={`${TD} whitespace-nowrap`}>{role.reports_to ? <span className="mono">{role.reports_to}</span> : '—'}</td>
            <td className={TD}>
              <span className="flex flex-wrap gap-1">
                {(role.permissions ?? []).map((permission, index) => (
                  <span key={`${permission.action}:${permission.resource}:${index}`} className="badge mono">{permission.action} → {permission.resource}</span>
                ))}
              </span>
            </td>
            {editable && (
              <td className={TD}>
                <span className="flex gap-1.5">
                  <button type="button" className="btn ghost" onClick={() => setEditing({ creating: false, draft: draftOf(role) })}>
                    {t('admin.roles.edit')}
                  </button>
                  <button type="button" className="btn ghost" onClick={() => setDeleting(role)}>
                    {t('admin.roles.delete')}
                  </button>
                </span>
              </td>
            )}
          </Row>
        ))}
      </Table>
      {editing && (
        <RoleFormModal devUser={devUser} creating={editing.creating} initial={editing.draft}
          roleOptions={roleOptions} templateVersion={view.template_version} propose={propose}
          onClose={() => setEditing(null)} onSaved={onSaved} onProposed={onProposed} />
      )}
      {deleting && (
        <RoleDeleteDialog devUser={devUser} role={deleting} templateVersion={view.template_version} propose={propose}
          onClose={() => setDeleting(null)} onDeleted={onSaved} onProposed={onProposed} />
      )}
    </div>
  );
}

/** Trang Quản trị (Spec 013, Spec 056, Spec 058): chỉ đọc cho người có `admin.view`; tab Role & quyền cho sửa
 * role khi có `role.manage` (mỗi lần lưu tạo Template version mới) hoặc gửi yêu cầu khi chỉ có `template.propose`;
 * tab Yêu cầu sửa Template để admin duyệt/từ chối. */
export const AdminView: React.FC<AdminViewProps> = ({ devUser, initialTab }) => {
  const { t } = useTranslation();
  const [tab, setTab] = useState<Tab>(() => TABS.find((item) => item === initialTab) ?? 'overview');
  const overview = useApiResource((signal) => getAdminOverview({ devUser, signal }), [devUser], undefined, `admin:overview:${devUser}`);
  const pendingChanges = useApiResource<{ items?: unknown[] } | null>((signal) => TEMPLATE_CHANGE_REQUESTS_UI
    ? listTemplateChanges({ devUser, signal, status: 'pending' }) : Promise.resolve(null), [devUser]);
  const tabCount: Partial<Record<Tab, number>> = {
    approvals: overview.data?.approvals_pending ?? 0,
    changes: pendingChanges.data?.items?.length ?? 0,
  };
  return (
    <section className="space-y-4" aria-label={t('admin.title')}>
      {/* Màn hẹp: 8 tab rộng hơn màn hình, cuộn ngang trong hàng tab thay vì làm tràn cả trang. */}
      <div className="overflow-x-auto pb-px">
        <div className="tabs min-w-max" role="tablist" aria-label={t('admin.title')}>
          {TABS.map((item) => (
            <button key={item} type="button" role="tab" aria-selected={tab === item}
              className={`tab !px-4 !py-2 !text-[14px] ${tab === item ? 'active' : ''}`} onClick={() => setTab(item)}>
              {t(`admin.tabs.${item}`)}
              {tabCount[item] ? <span className="ml-1.5 rounded-full bg-[color-mix(in_srgb,var(--red)_14%,transparent)] px-1.5 text-[11px] font-medium text-[var(--red)]" aria-label={t('admin.tabCount', { n: tabCount[item] })}>{tabCount[item]}</span> : null}
            </button>
          ))}
        </div>
      </div>
      <TabPanel active={tab === 'overview'}><OverviewTab devUser={devUser} /></TabPanel>
      <TabPanel active={tab === 'template'}>
        <div className="space-y-3">
          {/* Màn sửa Template (Spec 061/062): cần `role.manage`, server trả 403 cho người khác. Khung có chiều cao cố định vì editor tự cuộn. */}
          <div className="h-[calc(100vh-var(--topbar-height)-116px)] min-h-[560px] overflow-hidden">
            <TemplateEditorView devUser={devUser} />
          </div>
          <Disclosure label={t('admin.templateCompare')}><TemplateTab devUser={devUser} /></Disclosure>
        </div>
      </TabPanel>
      <TabPanel active={tab === 'runs'}><RunsTab devUser={devUser} /></TabPanel>
      <TabPanel active={tab === 'trace'}><TraceTab devUser={devUser} /></TabPanel>
      <TabPanel active={tab === 'approvals'}><ApprovalsTab devUser={devUser} /></TabPanel>
      <TabPanel active={tab === 'connectors'}><ConnectorsTab devUser={devUser} /></TabPanel>
      <TabPanel active={tab === 'roles'}><RolesTab devUser={devUser} /></TabPanel>
      {TEMPLATE_CHANGE_REQUESTS_UI && <TabPanel active={tab === 'changes'}><TemplateChangesTab devUser={devUser} /></TabPanel>}
      <TabPanel active={tab === 'audit'}><AuditTab devUser={devUser} /></TabPanel>
    </section>
  );
};

/** 200 của `GET /admin/overview` = được xem dashboard; 403 (hay lỗi khác) thì ẩn mục "Quản trị". */
export function useAdminAccess(devUser: string): boolean {
  const probe = useApiResource((signal) => getAdminOverview({ devUser, signal }).then(() => true), [devUser]);
  return probe.data === true;
}
