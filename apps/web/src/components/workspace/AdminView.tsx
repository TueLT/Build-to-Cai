import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  ApiError,
  createAdminRole,
  deleteAdminRole,
  getAdminConnectors,
  getAdminOverview,
  getAdminRoles,
  getAdminTemplateDiff,
  listAdminApprovals,
  listAdminAudit,
  listAdminRequests,
  listAdminRuns,
  listAdminTemplateVersions,
  updateAdminRole,
  type AdminQuery,
  type RoleAction,
  type RoleAssigneeView,
  type RoleConfigView,
  type RoleView,
  type RunStatus,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { useDirectory } from '../../api/useDirectory';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { Dropdown, type DropdownOption } from '../common/Dropdown';
import { Modal } from '../common/Modal';
import { TabPanel } from '../common/TabPanel';
import { RUN_STATUS_TONE, STATUS_TONE_BADGE_CLASS } from './apiLabels';
import { RefName } from './identityDisplay';

type Tab = 'overview' | 'runs' | 'approvals' | 'connectors' | 'roles' | 'audit' | 'template';
const TABS: Tab[] = ['overview', 'runs', 'approvals', 'connectors', 'roles', 'audit', 'template'];
type Range = 'all' | 'h1' | 'h24' | 'd7';
const RANGE_MS: Record<Exclude<Range, 'all'>, number> = { h1: 3_600_000, h24: 86_400_000, d7: 604_800_000 };
const RUN_STATUSES: RunStatus[] = ['queued', 'running', 'waiting_children', 'waiting_human', 'waiting_parent', 'succeeded', 'failed', 'cancelled'];
const REQUEST_STATUSES = ['queued', 'active', 'failed', 'finished', 'cancelled'] as const;

interface AdminViewProps {
  devUser: string;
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
  return value ? new Date(value).toLocaleString() : '—';
}

const TH = 'text-left font-semibold text-[11px] uppercase tracking-wider text-[var(--muted-foreground)] py-2.5 px-3 border-b border-[var(--border)]';
const TD = 'py-2 px-3 align-top';

function Table({ label, headers, children, empty }: { label: string; headers: string[]; children: React.ReactNode; empty: boolean }) {
  const { t } = useTranslation();
  return (
    <div className="rounded-xl border border-[var(--border)] bg-[var(--background)] overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full text-xs border-collapse" aria-label={label}>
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

function ListState({ loading, error, onRetry }: { loading: boolean; error: ApiError | null; onRetry: () => void }) {
  const { t } = useTranslation();
  if (error) return <ApiErrorBanner error={error} onRetry={onRetry} />;
  if (loading) return <ApiLoading label={t('admin.loading')} />;
  return null;
}

function RangeFilter({ value, onChange }: { value: Range; onChange: (value: Range) => void }) {
  const { t } = useTranslation();
  const options: DropdownOption<Range>[] = (['all', 'h1', 'h24', 'd7'] as const).map((item) => ({ value: item, label: t(`admin.range.${item}`) }));
  return <Dropdown<Range> options={options} value={value} onChange={onChange} showCheckmark aria-label={t('admin.range.label')} />;
}

// --- Tổng quan ---

function OverviewTab({ devUser }: AdminViewProps) {
  const { t } = useTranslation();
  const overview = useApiResource((signal) => getAdminOverview({ devUser, signal }), [devUser], undefined, `admin:overview:${devUser}`);
  if (overview.error) return <ApiErrorBanner error={overview.error} onRetry={overview.reload} />;
  if (overview.loading || !overview.data) return <ApiLoading label={t('admin.loading')} />;
  const data = overview.data;
  // Class đầy đủ (không ghép chuỗi) để Tailwind quét được.
  const blue = 'text-[var(--blue)]';
  const amber = 'text-[var(--amber)]';
  const red = 'text-[var(--red)]';
  // Hiện tại: theo trạng thái, không lọc lúc tạo. Sự kiện: trong cửa sổ 24 giờ theo thời điểm xảy ra (platform-core §15).
  const current: [string, number, string][] = [
    ['runsRunning', data.runs_running, blue], ['runsWaiting', data.runs_waiting, amber],
    ['approvalsPending', data.approvals_pending, amber],
  ];
  const events: [string, number, string][] = [
    ['runsFailed', data.runs_failed, red], ['approvalsExpired', data.approvals_expired, red],
    ['deadLetters', data.dead_letters, red], ['toolCallErrors', data.tool_call_errors, red],
  ];
  const group = (title: string, hint: string, stats: [string, number, string][]) => (
    <section aria-label={title} className="space-y-2">
      <div>
        <h3 className="text-sm font-semibold">{title}</h3>
        <p className="text-xs text-[var(--muted-foreground)]">{hint}</p>
      </div>
      <div className="grid gap-3 grid-cols-2 md:grid-cols-4">
        {stats.map(([key, value, tone]) => (
          <section key={key} aria-label={t(`admin.overview.${key}`)} className="rounded-xl border border-[var(--border)] p-3 space-y-1">
            <p className="text-[11px] uppercase tracking-wider text-[var(--muted-foreground)]">{t(`admin.overview.${key}`)}</p>
            <p className={`text-2xl font-bold ${value > 0 ? tone : ''}`}>{value}</p>
          </section>
        ))}
      </div>
    </section>
  );
  return (
    <div className="space-y-4">
      {group(t('admin.overview.current'), t('admin.overview.currentHint'), current)}
      {group(t('admin.overview.events'), t('admin.overview.window', { time: formatTime(data.window_start) }), events)}
      <dl className="text-xs grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">
        <dt className="text-[var(--muted-foreground)]">{t('admin.overview.tracing')}</dt>
        <dd>{t(data.tracing_enabled ? 'admin.overview.tracingOn' : 'admin.overview.tracingOff')}</dd>
        <dt className="text-[var(--muted-foreground)]">{t('admin.overview.traceLinks')}</dt>
        <dd>{t(data.trace_links_enabled ? 'admin.overview.traceLinksOn' : 'admin.overview.traceLinksOff')}</dd>
      </dl>
    </div>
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

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2.5">
        <Dropdown<'all' | RunStatus> options={statusOptions} value={status} onChange={setStatus} showCheckmark aria-label={t('admin.runs.statusFilter')} />
        <Dropdown<string> options={agentOptions} value={agent} onChange={setAgent} showCheckmark aria-label={t('admin.runs.agentFilter')} />
        <RangeFilter value={range} onChange={setRange} />
      </div>
      <section className="space-y-2" aria-label={t('admin.runs.title')}>
        <h3 className="text-sm font-semibold">{t('admin.runs.title')}</h3>
        <ListState loading={runs.loading} error={runs.error} onRetry={runs.reload} />
        {!runs.loading && !runs.error && (
          <Table label={t('admin.runs.title')} empty={runs.items.length === 0} headers={[
            t('admin.runs.columns.run'), t('admin.runs.columns.status'), t('admin.runs.columns.agent'),
            t('admin.runs.columns.initiator'), t('admin.runs.columns.failure'), t('admin.runs.columns.created'),
            t('admin.runs.columns.trace')]}>
            {runs.items.map((run) => (
              <Row key={run.run_id}>
                <td className={TD}><Mono value={run.run_id} />{run.parent_run_id && <div className="text-[10px] text-[var(--muted-foreground)]">↳ <Mono value={run.parent_run_id} /></div>}</td>
                <td className={TD}>
                  <span className={`badge mono ${STATUS_TONE_BADGE_CLASS[RUN_STATUS_TONE[run.status]]}`}>{run.status}</span>
                  {run.wait_reason && <span className="ml-1 text-[10px] text-[var(--muted-foreground)]">{run.wait_reason}</span>}
                </td>
                <td className={TD}><Mono value={run.agent_id} /></td>
                <td className={TD}><RefName refId={run.initiator_id} /></td>
                <td className={TD}><Mono value={run.failure_code} /></td>
                <td className={TD}>{formatTime(run.created_at)}</td>
                <td className={TD}>
                  {run.trace_url ? (
                    <a href={run.trace_url} target="_blank" rel="noopener noreferrer" className="underline hover:text-[var(--blue)]">
                      {t('admin.runs.openTrace')}
                    </a>
                  ) : '—'}
                </td>
              </Row>
            ))}
          </Table>
        )}
        {!runs.error && <LoadMore hasMore={runs.hasMore} loadingMore={runs.loadingMore} onLoadMore={() => void runs.loadMore()} />}
      </section>
      <section className="space-y-2" aria-label={t('admin.queue.title')}>
        <div className="flex flex-wrap items-center gap-2.5">
          <h3 className="text-sm font-semibold">{t('admin.queue.title')}</h3>
          <Dropdown options={requestOptions} value={requestStatus} onChange={setRequestStatus} showCheckmark aria-label={t('admin.queue.statusFilter')} />
        </div>
        <ListState loading={requests.loading} error={requests.error} onRetry={requests.reload} />
        {!requests.loading && !requests.error && (
          <Table label={t('admin.queue.title')} empty={requests.items.length === 0} headers={[
            t('admin.queue.columns.request'), t('admin.queue.columns.status'), t('admin.queue.columns.agent'),
            t('admin.queue.columns.requester'), t('admin.queue.columns.attempts'), t('admin.queue.columns.lease'),
            t('admin.queue.columns.nextAttempt'), t('admin.queue.columns.failure'), t('admin.queue.columns.created')]}>
            {requests.items.map((item) => (
              <Row key={item.request_id}>
                <td className={TD}><Mono value={item.request_id} /></td>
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
        {!requests.error && <LoadMore hasMore={requests.hasMore} loadingMore={requests.loadingMore} onLoadMore={() => void requests.loadMore()} />}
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
      <ListState loading={approvals.loading} error={approvals.error} onRetry={approvals.reload} />
      {!approvals.loading && !approvals.error && (
        <Table label={t('admin.tabs.approvals')} empty={approvals.items.length === 0} headers={[
          t('admin.approvals.columns.proposal'), t('admin.approvals.columns.kind'), t('admin.approvals.columns.action'),
          t('admin.approvals.columns.state'), t('admin.approvals.columns.approver'), t('admin.approvals.columns.decision'),
          t('admin.approvals.columns.expires'), t('admin.approvals.columns.created')]}>
          {approvals.items.map((item) => (
            <Row key={`${item.proposal_id}:${item.revision}`}>
              <td className={TD}><Mono value={item.proposal_id} /> <span className="text-[10px] text-[var(--muted-foreground)]">rev {item.revision}</span></td>
              <td className={TD}>{t(`approval.kind.${item.kind}`)}</td>
              <td className={TD}><Mono value={item.action} /></td>
              <td className={TD}><span className={`badge ${STATE_TONE[item.state]}`}>{t(`admin.approvals.state.${item.state}`)}</span></td>
              <td className={TD}><RefName refId={item.approver_ref} /></td>
              <td className={TD}>
                {item.decision ? (
                  <span className="space-y-0.5 block">
                    <span className="block">{t(`admin.approvals.choice.${item.decision.choice}`)}</span>
                    <RefName refId={item.decision.actor_id} />
                    <span className="block text-[10px] text-[var(--muted-foreground)]">{formatTime(item.decision.decided_at)}</span>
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
  if (connectors.loading || !connectors.data) return <ApiLoading label={t('admin.loading')} />;
  const { servers, tools, recent_calls: calls } = connectors.data;
  const c = (key: string) => t(`admin.connectors.columns.${key}`);
  return (
    <div className="space-y-5">
      <p className="text-xs text-[var(--muted-foreground)]">{t('admin.connectors.checkedNote')}</p>
      <section className="space-y-2" aria-label={t('admin.connectors.servers')}>
        <h3 className="text-sm font-semibold">{t('admin.connectors.servers')}</h3>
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
                <td className={TD}>{formatTime(server.checked_at)}{server.cached && <span className="block text-[10px] text-[var(--muted-foreground)]">{t('admin.connectors.cached')}</span>}</td>
              </Row>
            ))}
          </Table>
        )}
      </section>
      <section className="space-y-2" aria-label={t('admin.connectors.tools')}>
        <h3 className="text-sm font-semibold">{t('admin.connectors.tools')}</h3>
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
                  {tool.drift_reason && <span className="block text-[10px] text-[var(--muted-foreground)]">{t(`admin.connectors.driftReason.${tool.drift_reason}`)}</span>}
                </td>
                <td className={TD}><span className="flex flex-wrap gap-1">{tool.bound_agents.map((agent) => <span key={agent} className="badge mono">{agent}</span>)}</span></td>
                <td className={TD}>
                  {tool.limits ? (
                    <span className="mono text-[10px]" title={(tool.limits.custom ?? []).join(', ') || undefined}>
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
        <h3 className="text-sm font-semibold">{t('admin.connectors.calls')}</h3>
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
        <label className="text-[11px] text-[var(--muted-foreground)] flex flex-col gap-1">
          {t('admin.audit.action')}
          <input className={input} value={draft.action} placeholder={t('admin.audit.actionPlaceholder')}
            onChange={(event) => setDraft({ ...draft, action: event.target.value })} />
        </label>
        <label className="text-[11px] text-[var(--muted-foreground)] flex flex-col gap-1">
          {t('admin.audit.actor')}
          <input className={input} value={draft.actor} placeholder={t('admin.audit.actorPlaceholder')}
            onChange={(event) => setDraft({ ...draft, actor: event.target.value })} />
        </label>
        <Dropdown options={decisionOptions} value={decision} onChange={setDecision} showCheckmark aria-label={t('admin.audit.decisionFilter')} />
        <RangeFilter value={range} onChange={setRange} />
        <button type="submit" className="btn">{t('admin.audit.search')}</button>
      </form>
      <ListState loading={audit.loading} error={audit.error} onRetry={audit.reload} />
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
  if (diff.loading || !diff.data) return <ApiLoading label={t('admin.loading')} />;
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
        <h3 className="text-sm font-semibold">{t('admin.template.versions')}</h3>
        <ListState loading={versions.loading} error={versions.error} onRetry={versions.reload} />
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
          <h3 className="text-sm font-semibold">{t('admin.template.diff')}</h3>
          <div className="flex flex-wrap items-center gap-2.5">
            <Dropdown<string> options={options} value={String(fromVersion)} onChange={(value) => setFrom(Number(value))} showCheckmark aria-label={t('admin.template.from')} />
            <span aria-hidden="true">→</span>
            <Dropdown<string> options={options} value={String(toVersion)} onChange={(value) => setTo(Number(value))} showCheckmark aria-label={t('admin.template.to')} />
          </div>
          <p className="text-[11px] text-[var(--muted-foreground)]">{t('admin.template.diffNote')}</p>
          <TemplateDiff devUser={devUser} fromVersion={fromVersion} toVersion={toVersion} />
        </section>
      )}
    </div>
  );
}

// --- Role & quyền (Spec 056) ---

type RolePermissionDraft = { action: RoleAction; resource: string };
type RoleAssignee = RoleAssigneeView;

interface RoleDraft {
  roleId: string;
  title: string;
  responsibilities: string;
  reportsTo: string | null;
  permissions: RolePermissionDraft[];
  /** Người giữ role (principal `kind=user`) — tập cuối sau khi lưu. */
  people: RoleAssignee[];
  /** Agent có `supervisor_role` = role này — mỗi agent một role giám sát, gán là chuyển. */
  agents: RoleAssignee[];
}

/** Action khai được theo role, kèm tiền tố resource hợp lệ (ảnh của `template.validate`; server vẫn kiểm lại). */
const ROLE_ACTIONS: Record<string, string[]> = {
  'agent.execute': ['agent'], 'agent.read': ['agent'], 'agent.configure': ['agent'],
  'task.read': ['agent'], 'memory.read': ['agent'], 'memory.write': ['agent'],
  'task.create': ['role'], 'notification.create': ['role'],
  'knowledge.retrieve': ['corpus'], 'source.read': ['corpus', 'tool'],
  'admin.view': ['org'], 'agent.create': ['org'], 'connector.manage': ['org'], 'role.manage': ['org'],
};
const RESOURCE_PATTERN = /^(self|(agent|corpus|role|tool|org):[a-z0-9][a-z0-9_-]{0,62})$/;
const SLUG_PATTERN = /^[a-z0-9][a-z0-9-]{0,62}$/;

/** Nhãn + mô tả từng action (i18n); key thay '.' bằng '_' vì keySeparator của i18next. */
function actionLabelKey(action: string): string {
  return `admin.roles.actionLabel.${action.replace(/\./g, '_')}`;
}

function actionHelpKey(action: string): string {
  return `admin.roles.actionHelp.${action.replace(/\./g, '_')}`;
}

function parseResource(resource: string): { prefix: string; id: string } | null {
  if (resource === 'self') return null;
  const index = resource.indexOf(':');
  return index > 0 ? { prefix: resource.slice(0, index), id: resource.slice(index + 1) } : null;
}

/** Resource đọc được: agent hiện tên hiển thị (ID mono giữ trong dòng để đối chiếu), mục khác nguyên ID. */
function resourceLabel(resource: string, agentNames: Map<string, string>, t: (key: string) => string): string {
  if (resource === 'self') return t('admin.roles.resourceSelf');
  const parsed = parseResource(resource);
  if (parsed === null) return resource;
  const name = parsed.prefix === 'agent' ? agentNames.get(parsed.id) : undefined;
  return name ? `${name} (${resource})` : resource;
}

/** Tooltip của một dòng quyền: mô tả action + resource đang gán. */
function permissionTitle(permission: RolePermissionDraft, agentNames: Map<string, string>,
                         t: (key: string, opts?: Record<string, unknown>) => string): string {
  const help = t(actionHelpKey(permission.action));
  const parsed = parseResource(permission.resource);
  const scope = parsed === null ? '' : t(`admin.roles.resourceScope.${parsed.prefix}`, { id: parsed.id });
  return `${help}${scope ? `\n${scope}` : ''} — ${resourceLabel(permission.resource, agentNames, t)}`;
}

function draftOf(role: RoleView): RoleDraft {
  return {
    roleId: role.role_id, title: role.title, responsibilities: role.responsibilities ?? '',
    reportsTo: role.reports_to ?? null,
    permissions: (role.permissions ?? []).map((p) => ({ action: p.action, resource: p.resource })),
    people: (role.people ?? []).map((p) => ({ id: p.id, display_name: p.display_name })),
    agents: (role.agents ?? []).map((a) => ({ id: a.id, display_name: a.display_name })),
  };
}

function emptyDraft(): RoleDraft {
  return { roleId: '', title: '', responsibilities: '', reportsTo: null, permissions: [], people: [], agents: [] };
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

/** Form tạo/sửa role: quyền hiển thị từng dòng (chỉ gỡ được, thêm bằng khối "Thêm quyền"), kèm gán
 * người/agent. Quyền expire về server (validate Template + tạo version mới), FE chỉ chặn lỗi hiển nhiên.
 * Một lần lưu = một Template version mới chứa quyền + gán. */
function RoleFormModal({ devUser, creating, initial, view, templateVersion, onClose, onSaved }: {
  devUser: string;
  creating: boolean;
  initial: RoleDraft;
  view: RoleConfigView;
  templateVersion: number;
  onClose: () => void;
  onSaved: (version: number) => void;
}) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState<RoleDraft>(initial);
  // Gỡ agent đang thuộc role này cần role giám sát đích (mỗi agent đúng một role giám sát).
  const [moves, setMoves] = useState<Record<string, string>>({});
  const [moving, setMoving] = useState<RoleAssignee | null>(null);
  const [moveTo, setMoveTo] = useState('');
  // Khối "Thêm quyền": chọn action → xem mô tả → nhập resource → Thêm.
  const [newAction, setNewAction] = useState<RoleAction | ''>('');
  const [newResource, setNewResource] = useState('');
  const [newPerson, setNewPerson] = useState('');
  const [newAgent, setNewAgent] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const issues = draftIssues(draft, creating);
  const patch = (changes: Partial<RoleDraft>) => setDraft((current) => ({ ...current, ...changes }));
  const agentNames = useMemo(() => new Map((view.available_agents ?? []).map((a) => [a.id, a.display_name])), [view]);
  const initialAgentIds = useMemo(() => new Set(initial.agents.map((a) => a.id)), [initial]);
  const assignedPersonIds = useMemo(() => new Set(draft.people.map((p) => p.id)), [draft.people]);
  const assignedAgentIds = useMemo(() => new Set(draft.agents.map((a) => a.id)), [draft.agents]);
  const personOptions: DropdownOption<string>[] = (view.available_people ?? [])
    .filter((person) => !assignedPersonIds.has(person.id))
    .map((person) => ({ value: person.id, label: `${person.display_name} · ${person.id}` }));
  const agentOptions: DropdownOption<string>[] = (view.available_agents ?? [])
    .filter((agent) => !assignedAgentIds.has(agent.id))
    .map((agent) => ({ value: agent.id, label: `${agent.display_name} · ${agent.id}` }));
  const roleOptions: DropdownOption<string>[] = (view.roles ?? [])
    .filter((role) => role.role_id !== draft.roleId)
    .map((role) => ({ value: role.role_id, label: `${role.title} · ${role.role_id}` }));
  const save = async () => {
    setBusy(true);
    setError(null);
    const command = {
      title: draft.title.trim(), responsibilities: draft.responsibilities,
      reports_to: draft.reportsTo || null, permissions: draft.permissions,
      people: draft.people.map((person) => person.id), agents: draft.agents.map((agent) => agent.id),
      agent_moves: moves, expected_template_version: templateVersion,
    };
    try {
      const receipt = creating
        ? await createAdminRole({ role_id: draft.roleId, ...command }, { devUser })
        : await updateAdminRole(draft.roleId, command, { devUser });
      onSaved(receipt.template_version);
    } catch (cause) {
      setError(toRoleApiError(cause));
      setBusy(false);
    }
  };
  const addPermission = () => {
    if (newAction === '') return;
    patch({ permissions: [...draft.permissions, { action: newAction, resource: newResource.trim() }] });
    setNewAction('');
    setNewResource('');
  };
  const addPermissionReady = newAction !== '' && RESOURCE_PATTERN.test(newResource.trim())
    && (ROLE_ACTIONS[newAction] ?? []).some((prefix) => newResource.trim().startsWith(`${prefix}:`))
    && !draft.permissions.some((p) => p.action === newAction && p.resource === newResource.trim());
  const removePerson = (id: string) =>
    patch({ people: draft.people.filter((person) => person.id !== id) });
  const removeAgent = (assignee: RoleAssignee) => {
    if (!initialAgentIds.has(assignee.id)) {
      // Vừa thêm trong phiên sửa này: gỡ thẳng, chưa từng lưu nên không cần role đích.
      patch({ agents: draft.agents.filter((agent) => agent.id !== assignee.id) });
      setMoves((current) => { const { [assignee.id]: _drop, ...rest } = current; return rest; });
      return;
    }
    setMoving(assignee);
    setMoveTo('');
  };
  const confirmMove = () => {
    if (moving === null || moveTo === '') return;
    patch({ agents: draft.agents.filter((agent) => agent.id !== moving.id) });
    setMoves((current) => ({ ...current, [moving.id]: moveTo }));
    setMoving(null);
    setMoveTo('');
  };
  const input = 'h-[var(--control-height)] px-3 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--background)] text-xs w-full';
  const actionOptions: DropdownOption<string>[] = Object.keys(ROLE_ACTIONS).map((value) => ({
    value, label: `${t(actionLabelKey(value))} (${value})`,
  }));
  const newPrefixes = newAction === '' ? [] : ROLE_ACTIONS[newAction] ?? [];
  return (
    <Modal isOpen onClose={onClose} size="lg"
      title={creating ? t('admin.roles.formTitleCreate') : t('admin.roles.formTitleEdit', { role: draft.roleId })}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('admin.roles.cancel')}</button>
          <button type="button" className="btn primary" disabled={busy || issues.length > 0}
            onClick={() => void save()}>{busy ? t('admin.roles.saving') : t('admin.roles.save')}</button>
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
            <span className="text-[10px] text-[var(--muted-foreground)]">{t('admin.roles.roleIdHint')}</span>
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
          <ul className="space-y-1" aria-label={t('admin.roles.permissions')}>
            {draft.permissions.map((permission, index) => (
              <li key={`${permission.action}:${permission.resource}:${index}`}
                className="flex items-center gap-2 rounded border border-[var(--border)] px-2 py-1.5">
                <span className="min-w-0 flex-1 truncate" title={permissionTitle(permission, agentNames, t)}>
                  <span className="font-semibold">{t(actionLabelKey(permission.action))}</span>
                  <span className="text-[var(--muted-foreground)]"> — </span>
                  <span className="mono">{resourceLabel(permission.resource, agentNames, t)}</span>
                </span>
                <button type="button" className="btn ghost" aria-label={`${t('admin.roles.removePermission')} ${index + 1}`}
                  onClick={() => patch({ permissions: draft.permissions.filter((_, i) => i !== index) })}>✕</button>
              </li>
            ))}
            {draft.permissions.length === 0 && (
              <li className="text-[11px] text-[var(--muted-foreground)]">{t('admin.roles.noPermission')}</li>
            )}
          </ul>
          <div className="space-y-1 rounded border border-dashed border-[var(--border)] p-2">
            <p className="text-[11px] font-semibold text-[var(--muted-foreground)]">{t('admin.roles.addPermission')}</p>
            <div className="flex flex-wrap items-center gap-2">
              <Dropdown<string> options={actionOptions} value={newAction} showCheckmark width="auto"
                aria-label={t('admin.roles.action')} onChange={(action) => { setNewAction(action as RoleAction); setNewResource(''); }} />
              <input className={`${input} mono min-w-[220px] flex-1`} value={newResource}
                aria-label={t('admin.roles.resource')} placeholder={newPrefixes.map((prefix) => `${prefix}:…`).join(' / ')}
                onChange={(event) => setNewResource(event.target.value)} />
              <button type="button" className="btn" disabled={!addPermissionReady} onClick={addPermission}>
                {t('admin.roles.add')}
              </button>
            </div>
            {newAction !== '' && (
              <p className="text-[11px] text-[var(--muted-foreground)]" title={t(actionHelpKey(newAction))}>
                {t(actionHelpKey(newAction))}
              </p>
            )}
          </div>
        </fieldset>
        <fieldset className="space-y-2">
          <legend className="text-sm font-semibold">{t('admin.roles.assignPeople')}</legend>
          <AssigneeChips assignees={draft.people} emptyText={t('admin.roles.noPerson')}
            removeLabel={t('admin.roles.removePerson')} onRemove={(person) => removePerson(person.id)} />
          <div className="flex flex-wrap items-center gap-2">
            <Dropdown<string> options={personOptions} value={newPerson} showCheckmark width="auto"
              aria-label={t('admin.roles.assignPersonSelect')} onChange={setNewPerson} />
            <button type="button" className="btn" disabled={newPerson === ''}
              onClick={() => { const person = (view.available_people ?? []).find((item) => item.id === newPerson); if (person) { patch({ people: [...draft.people, person] }); setNewPerson(''); } }}>
              {t('admin.roles.add')}
            </button>
          </div>
          <p className="text-[10px] text-[var(--muted-foreground)]">{t('admin.roles.assignPeopleHint')}</p>
        </fieldset>
        <fieldset className="space-y-2">
          <legend className="text-sm font-semibold">{t('admin.roles.assignAgents')}</legend>
          <AssigneeChips assignees={draft.agents} emptyText={t('admin.roles.noAgent')}
            removeLabel={t('admin.roles.removeAgent')} onRemove={removeAgent} />
          {moving && (
            <div className="flex flex-wrap items-center gap-2 rounded border border-[var(--amber)] p-2" role="group"
              aria-label={t('admin.roles.moveTitle', { agent: moving.display_name })}>
              <span>{t('admin.roles.moveTitle', { agent: moving.display_name })}</span>
              <Dropdown<string> options={roleOptions} value={moveTo} showCheckmark width="auto"
                aria-label={t('admin.roles.moveTargetLabel')} onChange={setMoveTo} />
              <button type="button" className="btn" disabled={moveTo === ''} onClick={confirmMove}>
                {t('admin.roles.moveConfirm')}
              </button>
              <button type="button" className="btn ghost" onClick={() => { setMoving(null); setMoveTo(''); }}>
                {t('admin.roles.cancel')}
              </button>
            </div>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <Dropdown<string> options={agentOptions} value={newAgent} showCheckmark width="auto"
              aria-label={t('admin.roles.assignAgentSelect')} onChange={setNewAgent} />
            <button type="button" className="btn" disabled={newAgent === ''}
              onClick={() => { const agent = (view.available_agents ?? []).find((item) => item.id === newAgent); if (agent) { patch({ agents: [...draft.agents, agent] }); setNewAgent(''); } }}>
              {t('admin.roles.add')}
            </button>
          </div>
          <p className="text-[10px] text-[var(--muted-foreground)]">{t('admin.roles.assignAgentsHint')}</p>
        </fieldset>
        {issues.length > 0 && (
          <ul className="space-y-0.5 text-[11px] text-[var(--amber)]" role="note">
            {issues.map((issue) => <li key={issue}>{issue}</li>)}
          </ul>
        )}
        {error && <ApiErrorBanner error={error} />}
      </div>
    </Modal>
  );
}

/** Chip người/agent: tên hiển thị, hover ra ID; nút ✕ gỡ chỉ ở chỗ cho sửa (bảng chỉ đọc không có). */
function AssigneeChips({ assignees, emptyText, removeLabel, onRemove }: {
  assignees: RoleAssignee[];
  emptyText: string;
  removeLabel: string;
  onRemove?: (assignee: RoleAssignee) => void;
}) {
  if (assignees.length === 0) return <p className="text-[11px] text-[var(--muted-foreground)]">{emptyText}</p>;
  return (
    <span className="flex flex-wrap gap-1">
      {assignees.map((assignee) => (
        <span key={assignee.id} className="badge" title={assignee.id}>
          {assignee.display_name}
          {onRemove && (
            <button type="button" className="ml-1" aria-label={`${removeLabel} ${assignee.display_name}`}
              onClick={() => onRemove(assignee)}>✕</button>
          )}
        </span>
      ))}
    </span>
  );
}

function RoleDeleteDialog({ devUser, role, templateVersion, onClose, onDeleted }: {
  devUser: string; role: RoleView; templateVersion: number; onClose: () => void; onDeleted: (version: number) => void;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const remove = async () => {
    setBusy(true);
    setError(null);
    try {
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
          <button type="button" className="btn primary" disabled={busy} onClick={() => void remove()}>
            {busy ? t('admin.roles.saving') : t('admin.roles.deleteConfirm')}
          </button>
        </>
      )}>
      <p className="text-sm">{t('admin.roles.deleteBody')}</p>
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
  if (roles.error) return <ApiErrorBanner error={roles.error} onRetry={roles.reload} />;
  if (roles.loading || !roles.data) return <ApiLoading label={t('admin.loading')} />;
  const view = roles.data;
  const roleList = view.roles ?? [];
  const onSaved = (version: number) => {
    setEditing(null);
    setDeleting(null);
    setSavedVersion(version);
    roles.reload();
  };
  return (
    <div className="space-y-3">
      <p className="text-xs text-[var(--muted-foreground)]">{t('admin.roles.note')}</p>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-[var(--muted-foreground)]">
          {view.can_manage ? t('admin.roles.manageOn') : t('admin.roles.manageOff')}
        </p>
        {view.can_manage && (
          <button type="button" className="btn primary"
            onClick={() => setEditing({ creating: true, draft: emptyDraft() })}>
            + {t('admin.roles.create')}
          </button>
        )}
      </div>
      {savedVersion !== null && (
        <p className="text-xs text-[var(--green)]" role="status">{t('admin.roles.saved', { version: savedVersion })}</p>
      )}
      <Table label={t('admin.roles.title')} empty={roleList.length === 0} headers={[
        t('admin.roles.columns.role'), t('admin.roles.columns.title'), t('admin.roles.columns.reportsTo'),
        t('admin.roles.columns.people'), t('admin.roles.columns.agents'),
        ...(view.can_manage ? [t('admin.roles.columns.actions')] : []),
      ]}>
        {roleList.map((role) => (
          <Row key={role.role_id}>
            <td className={TD}><Mono value={role.role_id} /></td>
            <td className={TD}>
              {role.title}
              {role.responsibilities && <div className="text-[10px] text-[var(--muted-foreground)]">{role.responsibilities}</div>}
            </td>
            <td className={TD}>{role.reports_to ? <Mono value={role.reports_to} /> : '—'}</td>
            <td className={TD}>
              <AssigneeChips assignees={role.people ?? []} emptyText="—"
                removeLabel={t('admin.roles.removePerson')} />
            </td>
            <td className={TD}>
              <AssigneeChips assignees={role.agents ?? []} emptyText="—"
                removeLabel={t('admin.roles.removeAgent')} />
            </td>
            {view.can_manage && (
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
        <RoleFormModal devUser={devUser} creating={editing.creating} initial={editing.draft} view={view}
          templateVersion={view.template_version} onClose={() => setEditing(null)} onSaved={onSaved} />
      )}
      {deleting && (
        <RoleDeleteDialog devUser={devUser} role={deleting} templateVersion={view.template_version}
          onClose={() => setDeleting(null)} onDeleted={onSaved} />
      )}
    </div>
  );
}

/** Trang Quản trị (Spec 013, Spec 056): chỉ đọc cho người có `admin.view`; tab Role & quyền cho sửa
 * role khi có `role.manage` (mỗi lần lưu tạo Template version mới). */
export const AdminView: React.FC<AdminViewProps> = ({ devUser }) => {
  const { t } = useTranslation();
  const [tab, setTab] = useState<Tab>('overview');
  return (
    <section className="space-y-4" aria-label={t('admin.title')}>
      <div className="space-y-1">
        <p className="text-xs text-[var(--muted-foreground)]">{t('admin.readOnly')}</p>
      </div>
      <div className="tabs" role="tablist" aria-label={t('admin.title')}>
        {TABS.map((item) => (
          <button key={item} type="button" role="tab" aria-selected={tab === item}
            className={`tab ${tab === item ? 'active' : ''}`} onClick={() => setTab(item)}>
            {t(`admin.tabs.${item}`)}
          </button>
        ))}
      </div>
      <TabPanel active={tab === 'overview'}><OverviewTab devUser={devUser} /></TabPanel>
      <TabPanel active={tab === 'runs'}><RunsTab devUser={devUser} /></TabPanel>
      <TabPanel active={tab === 'approvals'}><ApprovalsTab devUser={devUser} /></TabPanel>
      <TabPanel active={tab === 'connectors'}><ConnectorsTab devUser={devUser} /></TabPanel>
      <TabPanel active={tab === 'roles'}><RolesTab devUser={devUser} /></TabPanel>
      <TabPanel active={tab === 'audit'}><AuditTab devUser={devUser} /></TabPanel>
      <TabPanel active={tab === 'template'}><TemplateTab devUser={devUser} /></TabPanel>
    </section>
  );
};

/** 200 của `GET /admin/overview` = được xem dashboard; 403 (hay lỗi khác) thì ẩn mục "Quản trị". */
export function useAdminAccess(devUser: string): boolean {
  const probe = useApiResource((signal) => getAdminOverview({ devUser, signal }).then(() => true), [devUser]);
  return probe.data === true;
}
