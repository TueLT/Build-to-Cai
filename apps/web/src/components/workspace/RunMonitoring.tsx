import React, { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  getAdminCostMetrics, getAdminFeedbackMetrics, getAdminLlmMetrics, getAdminRunMetrics,
  type AdminFeedbackMetricsView, type AdminLlmMetricsView, type AdminMetricSeries, type AdminRunMetricsView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { useDirectory } from '../../api/useDirectory';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { Dropdown, type DropdownOption } from '../common/Dropdown';
import { AreaChart, Legend, SERIES_COLORS, type ChartSeries } from './AreaChart';
import { useTablistKeys } from '../common/useTablistKeys';
import { LoadingRegion } from '../common/Loading';
import { errorHintKey } from './traceParts';
import { dateOptions } from '../../lib/locale';

type Range = '24h' | '7d' | '14d';
type Group = 'none' | 'agent';
type LlmGroup = 'none' | 'model';
type MonitorTab = 'traces' | 'llm' | 'cost' | 'tools' | 'agents' | 'feedback';
const TABS: MonitorTab[] = ['traces', 'llm', 'cost', 'tools', 'agents', 'feedback'];

function ChartCard({ title, series, xLabels, yLabel, formatY, yMax, wide = false }: {
  title: string; series: ChartSeries[]; xLabels: string[]; yLabel: string; formatY?: (value: number) => string; yMax?: number; wide?: boolean;
}) {
  return (
    <section aria-label={title} className={`min-w-0 rounded-xl border border-[var(--border)] bg-[var(--background)] p-4 ${wide ? 'lg:col-span-2' : ''}`}>
      <h3 className="mb-2 text-base font-semibold">{title}</h3>
      <Legend series={series} align="start" />
      <div className="mt-2">
        <AreaChart series={series} xLabels={xLabels} ariaLabel={title} yLabel={yLabel} formatY={formatY} yMax={yMax} />
      </div>
    </section>
  );
}

function Tile({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0 rounded-xl border border-[var(--border)] bg-[var(--background)] px-4 py-3">
      <p className="text-xs text-[var(--muted-foreground)]">{label}</p>
      <p className="text-2xl font-semibold tabular-nums">{value}</p>
    </div>
  );
}

/** Nhãn trục x: các mốc cách đều; khoảng 24 giờ ghi giờ, dài hơn ghi ngày (theo múi giờ hiển thị, Spec 140 §8c). */
function axisLabels(buckets: string[], range: Range, locale: string): string[] {
  const wanted = 6;
  const last = buckets.length - 1;
  return Array.from({ length: wanted }, (_, i) => {
    const date = new Date(buckets[Math.round((i / (wanted - 1)) * last)]);
    return range === '24h'
      ? date.toLocaleTimeString(locale, dateOptions({ hour: '2-digit', minute: '2-digit' }))
      : date.toLocaleDateString(locale, dateOptions({ day: 'numeric', month: 'numeric' }));
  });
}

const rate = (error: number, success: number): number | null => (error + success > 0 ? (error / (error + success)) * 100 : null);
const seconds = (value: number | null) => (value === null ? null : Math.round(value / 10) / 100);
const sum = (values: (number | null)[]) => values.reduce<number>((total, value) => total + (value ?? 0), 0);
const pickColor = (index: number) => SERIES_COLORS[index % SERIES_COLORS.length];

/** Khung chung cho số liệu đọc từ LangSmith: đang tải, tracing tắt, không đọc được (kèm tên lỗi và gợi ý, thử lại). */
export function LangSmithStates({ state, errorType, loading, error, onRetry, skeleton, children }: {
  state: 'ok' | 'tracing_off' | 'unavailable' | undefined; errorType?: string | null; loading: boolean; error: Parameters<typeof ApiErrorBanner>[0]['error'] | null;
  onRetry: () => void; skeleton?: React.ReactNode; children: () => React.ReactNode;
}) {
  const { t } = useTranslation();
  if (error) return <ApiErrorBanner error={error} onRetry={onRetry} />;
  if (loading || !state) {
    return skeleton ? <LoadingRegion loading label={t('traceTab.monitor.loadingLangsmith')} skeleton={skeleton} /> : <ApiLoading label={t('traceTab.monitor.loadingLangsmith')} />;
  }
  if (state === 'tracing_off') return <p className="text-sm text-[var(--muted-foreground)]">{t('admin.trace.tracingOff')}</p>;
  if (state === 'unavailable') {
    return (
      <div role="alert" className="space-y-2 text-sm">
        <div className="flex flex-wrap items-center gap-3">
          <span>{t('traceTab.monitor.langsmithUnavailable')}</span>
          <button type="button" className="btn ghost" onClick={onRetry}>{t('common.retry')}</button>
        </div>
        {errorType ? <p className="text-xs text-[var(--muted-foreground)]"><span className="mono">{errorType}</span> · {t(`admin.trace.errorHint.${errorHintKey(errorType)}`)}</p> : null}
      </div>
    );
  }
  return <>{children()}</>;
}

/** Lời gọi LLM: đọc từ LangSmith (run_type=llm), cache ngắn ở backend. Chi phí & Token không nhóm: sổ usage của cAI
 * (Spec 122, mọi lời gọi provider kể cả lời gọi phụ); nhóm theo model vẫn từ LangSmith. */
function LlmCharts({ devUser, range, group, kind, labels }: { devUser: string; range: Range; group: LlmGroup; kind: 'llm' | 'cost'; labels: (view: { buckets: string[] }) => string[] }) {
  const { t, i18n } = useTranslation();
  // Chi phí & Token không nhóm theo model: sổ usage của cAI; còn lại cần từng lời gọi model trên LangSmith.
  const fromRoots = kind === 'cost' && group === 'none';
  const data = useApiResource((signal) => (fromRoots
    ? getAdminCostMetrics({ range }, { devUser, signal })
    : getAdminLlmMetrics({ range, groupBy: group }, { devUser, signal })), [devUser, range, group, fromRoots], undefined,
  `admin:${fromRoots ? 'cost' : 'llm'}-metrics:${devUser}:${range}:${group}`);
  const view: AdminLlmMetricsView | undefined = data.data ?? undefined;
  const base = view?.series ?? [];
  const all = group === 'none';
  const xLabels = view ? labels(view) : [];
  const name = (key: string) => key;
  return (
    <LangSmithStates state={view?.state} errorType={view?.error_type} loading={data.loading} error={data.error} onRetry={data.reload}>
      {() => (<>
      {view?.truncated ? <p role="status" className="mb-2 text-xs text-[var(--amber)]">{t('traceTab.monitor.truncated')}</p> : null}
      {kind === 'llm' ? (() => {
        const count: ChartSeries[] = all
          ? [{ key: 'ok', label: t('traceTab.monitor.success'), color: 'var(--chart-2)', values: base[0].calls.map((value, i) => value - base[0].errors[i]) }, { key: 'err', label: t('traceTab.monitor.error'), color: 'var(--chart-4)', values: base[0].errors }]
          : base.map((item, index) => ({ key: item.key, label: name(item.key), color: pickColor(index), values: item.calls }));
        const latency: ChartSeries[] = all
          ? [{ key: 'p50', label: 'P50', color: 'var(--chart-1)', values: base[0].p50_ms.map(seconds) }, { key: 'p99', label: 'P99', color: 'var(--chart-3)', values: base[0].p99_ms.map(seconds) }]
          : base.map((item, index) => ({ key: item.key, label: `${name(item.key)} · P50`, color: pickColor(index), values: item.p50_ms.map(seconds) }));
        const errorRate: ChartSeries[] = base.map((item, index) => ({ key: item.key, label: all ? t('traceTab.monitor.llmCalls') : name(item.key), color: all ? 'var(--chart-1)' : pickColor(index), values: item.errors.map((value, i) => (item.calls[i] > 0 ? (value / item.calls[i]) * 100 : null)) }));
        return (
          <div className="grid gap-4 lg:grid-cols-2">
            <ChartCard title={t('traceTab.monitor.llmCallCount')} series={count} xLabels={xLabels} yLabel={t('traceTab.monitor.numberOfCalls')} />
            <ChartCard title={t('traceTab.monitor.llmLatency')} series={latency} xLabels={xLabels} yLabel={t('traceTab.monitor.seconds')} />
            <ChartCard wide title={t('traceTab.monitor.llmErrorRate')} series={errorRate} xLabels={xLabels} yLabel="%" yMax={100} formatY={(value) => `${Math.round(value)}%`} />
          </div>
        );
      })() : (() => {
        const prompt = base.reduce((total, item) => total + sum(item.prompt_tokens), 0);
        const completion = base.reduce((total, item) => total + sum(item.completion_tokens), 0);
        const cost = base.reduce((total, item) => total + sum(item.cost_usd), 0);
        const tokens: ChartSeries[] = all
          ? [{ key: 'prompt', label: t('traceTab.monitor.promptTokens'), color: 'var(--chart-1)', values: base[0].prompt_tokens }, { key: 'completion', label: t('traceTab.monitor.completionTokens'), color: 'var(--chart-2)', values: base[0].completion_tokens }]
          : base.map((item, index) => ({ key: item.key, label: name(item.key), color: pickColor(index), values: item.prompt_tokens.map((value, i) => value + item.completion_tokens[i]) }));
        const costSeries: ChartSeries[] = base.map((item, index) => ({ key: item.key, label: all ? t('traceTab.monitor.costSeries') : name(item.key), color: all ? 'var(--amber)' : pickColor(index), values: item.cost_usd }));
        return (
          <div className="space-y-0">
            <div className="mb-4 grid grid-cols-2 gap-4 sm:grid-cols-4">
              <Tile label={t('traceTab.monitor.totalTokens')} value={(prompt + completion).toLocaleString(i18n.language)} />
              <Tile label={t('traceTab.monitor.promptTokens')} value={prompt.toLocaleString(i18n.language)} />
              <Tile label={t('traceTab.monitor.completionTokens')} value={completion.toLocaleString(i18n.language)} />
              <Tile label={t('traceTab.monitor.totalCost')} value={`$${cost.toLocaleString(i18n.language, { minimumFractionDigits: 2, maximumFractionDigits: 4 })}`} />
            </div>
            <div className="grid gap-4 lg:grid-cols-2">
              <ChartCard title={t('traceTab.monitor.tokensOverTime')} series={tokens} xLabels={xLabels} yLabel={t('traceTab.monitor.tokens')} />
              <ChartCard title={t('traceTab.monitor.costOverTime')} series={costSeries} xLabels={xLabels} yLabel="USD" formatY={(value) => `$${Math.round(value * 1000) / 1000}`} />
            </div>
          </div>
        );
      })()}
      </>)}
    </LangSmithStates>
  );
}

/** Điểm phản hồi (feedback) của trace đọc từ LangSmith; hệ thống cAI chưa tự tạo điểm. */
function FeedbackCharts({ devUser, range, labels }: { devUser: string; range: Range; labels: (view: { buckets: string[] }) => string[] }) {
  const { t } = useTranslation();
  const data = useApiResource((signal) => getAdminFeedbackMetrics({ range }, { devUser, signal }), [devUser, range], undefined, `admin:feedback-metrics:${devUser}:${range}`);
  const view: AdminFeedbackMetricsView | undefined = data.data ?? undefined;
  const xLabels = view ? labels(view) : [];
  const score: ChartSeries[] = (view?.series ?? []).map((item, index) => ({ key: item.key, label: item.key, color: pickColor(index), values: item.avg }));
  const count: ChartSeries[] = (view?.series ?? []).map((item, index) => ({ key: item.key, label: item.key, color: pickColor(index), values: item.count }));
  return (
    <LangSmithStates state={view?.state} errorType={view?.error_type} loading={data.loading} error={data.error} onRetry={data.reload}>
      {() => (view && view.series.length === 0 ? (
        <section aria-label={t('traceTab.monitor.tab.feedback')} className="rounded-xl border border-[var(--border)] p-6 text-sm text-[var(--muted-foreground)]">
          <p>{t('traceTab.monitor.noFeedback')}</p>
        </section>
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          <ChartCard title={t('traceTab.monitor.feedbackScore')} series={score} xLabels={xLabels} yLabel={t('traceTab.monitor.score')} />
          <ChartCard title={t('traceTab.monitor.feedbackCount')} series={count} xLabels={xLabels} yLabel={t('traceTab.monitor.numberOfRatings')} />
        </div>
      ))}
    </LangSmithStates>
  );
}

/**
 * Tổng quan trace kiểu trang Monitoring của LangSmith (Spec 062): chọn khoảng thời gian, chuyển nhóm biểu đồ, nhóm theo agent
 * hoặc model. Trace, Công cụ, Agent lấy từ DB của cAI (`run-metrics`); Lời gọi LLM, Chi phí & Token, Điểm phản hồi đọc từ
 * LangSmith qua backend (cần tracing bật và kết nối được LangSmith).
 */
/**
 * Một thanh công cụ duy nhất: khoảng thời gian, nhóm biểu đồ (tablist), rồi "Nhóm theo" và `viewSwitch` (Biểu đồ / Danh sách,
 * nằm ngoài tablist) ở mép phải. `range`/`onRangeChange`: khoảng thời gian dùng chung với danh sách trace; thiếu thì tự giữ.
 */
export function RunMonitoring({ devUser, range: rangeProp, onRangeChange, viewSwitch }: {
  devUser: string; range?: Range; onRangeChange?: (range: Range) => void; viewSwitch?: React.ReactNode;
}) {
  const onTabKeys = useTablistKeys();
  const { t, i18n } = useTranslation();
  const { agents } = useDirectory();
  const [ownRange, setOwnRange] = useState<Range>('7d');
  const range = rangeProp ?? ownRange;
  const setRange = onRangeChange ?? setOwnRange;
  const [group, setGroup] = useState<Group>('none');
  const [llmGroup, setLlmGroup] = useState<LlmGroup>('none');
  const [tab, setTab] = useState<MonitorTab>('traces');
  const fromDb = tab === 'traces' || tab === 'tools' || tab === 'agents';
  const grouped: Group = tab === 'agents' ? 'agent' : group;
  const metrics = useApiResource((signal) => getAdminRunMetrics({ range, groupBy: grouped }, { devUser, signal }), [devUser, range, grouped, fromDb], undefined, `admin:run-metrics:${devUser}:${range}:${grouped}`);

  const rangeOptions: DropdownOption<Range>[] = (['24h', '7d', '14d'] as const).map((value) => ({ value, label: t(`traceTab.monitor.range.${value}`) }));
  const groupOptions: DropdownOption<Group>[] = (['none', 'agent'] as const).map((value) => ({ value, label: t(`traceTab.monitor.group.${value}`) }));
  const llmGroupOptions: DropdownOption<LlmGroup>[] = (['none', 'model'] as const).map((value) => ({ value, label: t(`traceTab.monitor.group.${value}`) }));

  const view: AdminRunMetricsView | undefined = metrics.data ?? undefined;
  const labels = useMemo(() => (view ? axisLabels(view.buckets, range, i18n.language) : []), [view, range, i18n.language]);
  const labelsOf = (v: { buckets: string[] }) => axisLabels(v.buckets, range, i18n.language);
  const nameOf = (key: string) => (key === 'all' ? '' : agents.find((agent) => agent.agent_id === key)?.name ?? key);
  const colored = (items: AdminMetricSeries[]) => items.map((item, index) => ({ item, color: pickColor(index) }));

  const dbCharts = () => {
    if (!view) return null;
    const base = view.series;
    const all = base.length === 1 && base[0].key === 'all';
    if (tab === 'traces' || tab === 'agents') {
      const count: ChartSeries[] = all
        ? [{ key: 'success', label: t('traceTab.monitor.success'), color: 'var(--chart-2)', values: base[0].success }, { key: 'error', label: t('traceTab.monitor.error'), color: 'var(--chart-4)', values: base[0].error }]
        : colored(base).map(({ item, color }) => ({ key: item.key, label: nameOf(item.key), color, values: item.runs }));
      const latency: ChartSeries[] = all
        ? [{ key: 'p50', label: 'P50', color: 'var(--chart-1)', values: base[0].p50_ms.map(seconds) }, { key: 'p99', label: 'P99', color: 'var(--chart-3)', values: base[0].p99_ms.map(seconds) }]
        : colored(base).map(({ item, color }) => ({ key: item.key, label: `${nameOf(item.key)} · P50`, color, values: item.p50_ms.map(seconds) }));
      const errorRate: ChartSeries[] = all
        ? [{ key: 'rate', label: t('traceTab.monitor.traces'), color: 'var(--chart-1)', values: base[0].error.map((value, i) => rate(value, base[0].success[i])) }]
        : colored(base).map(({ item, color }) => ({ key: item.key, label: nameOf(item.key), color, values: item.error.map((value, i) => rate(value, item.success[i])) }));
      return (
        <div className="grid gap-4 lg:grid-cols-2">
          <ChartCard title={t('traceTab.monitor.traceCount')} series={count} xLabels={labels} yLabel={t('traceTab.monitor.numberOfRuns')} />
          <ChartCard title={t('traceTab.monitor.traceLatency')} series={latency} xLabels={labels} yLabel={t('traceTab.monitor.seconds')} />
          <ChartCard wide title={t('traceTab.monitor.traceErrorRate')} series={errorRate} xLabels={labels} yLabel="%" yMax={100} formatY={(value) => `${Math.round(value)}%`} />
        </div>
      );
    }
    // Tools
    const calls: ChartSeries[] = all
      ? [{ key: 'calls', label: t('traceTab.monitor.toolCalls'), color: 'var(--chart-1)', values: base[0].tool_calls }, { key: 'errors', label: t('traceTab.monitor.error'), color: 'var(--chart-4)', values: base[0].tool_errors }]
      : colored(base).map(({ item, color }) => ({ key: item.key, label: nameOf(item.key), color, values: item.tool_calls }));
    const toolRate: ChartSeries[] = all
      ? [{ key: 'rate', label: t('traceTab.monitor.tools'), color: 'var(--chart-1)', values: base[0].tool_errors.map((value, i) => (base[0].tool_calls[i] > 0 ? (value / base[0].tool_calls[i]) * 100 : null)) }]
      : colored(base).map(({ item, color }) => ({ key: item.key, label: nameOf(item.key), color, values: item.tool_errors.map((value, i) => (item.tool_calls[i] > 0 ? (value / item.tool_calls[i]) * 100 : null)) }));
    return (
      <div className="grid gap-4 lg:grid-cols-2">
        <ChartCard title={t('traceTab.monitor.toolCallCount')} series={calls} xLabels={labels} yLabel={t('traceTab.monitor.numberOfCalls')} />
        <ChartCard title={t('traceTab.monitor.toolErrorRate')} series={toolRate} xLabels={labels} yLabel="%" yMax={100} formatY={(value) => `${Math.round(value)}%`} />
      </div>
    );
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2.5">
        <Dropdown<Range> options={rangeOptions} value={range} onChange={setRange} showCheckmark aria-label={t('traceTab.monitor.timeRange')} />
        <div className="flex flex-wrap items-center gap-1" role="tablist" aria-label={t('traceTab.monitor.sections')} onKeyDown={onTabKeys}>
          {TABS.map((id) => (
            <button key={id} type="button" role="tab" aria-selected={tab === id} tabIndex={tab === id ? 0 : -1} onClick={() => setTab(id)}
              className={`rounded-md px-3 py-1.5 text-sm [@media(pointer:coarse)]:min-h-11 ${tab === id ? 'bg-[var(--sidebar)] font-medium text-[var(--foreground)]' : 'text-[var(--muted-foreground)] hover:text-[var(--foreground)]'}`}>
              {t(`traceTab.monitor.tab.${id}`)}
            </button>
          ))}
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-2.5">
          {tab !== 'agents' && tab !== 'feedback' ? (
            <span className="flex items-center gap-2 text-sm text-[var(--muted-foreground)]">
              {t('traceTab.monitor.groupBy')}
              {tab === 'llm' || tab === 'cost'
                ? <Dropdown<LlmGroup> options={llmGroupOptions} value={llmGroup} onChange={setLlmGroup} showCheckmark aria-label={t('traceTab.monitor.groupBy')} />
                : <Dropdown<Group> options={groupOptions} value={group} onChange={setGroup} showCheckmark aria-label={t('traceTab.monitor.groupBy')} />}
            </span>
          ) : null}
          {viewSwitch}
        </div>
      </div>

      {fromDb ? (
        <>
          {metrics.error ? <ApiErrorBanner error={metrics.error} onRetry={metrics.reload} /> : null}
          {!metrics.error && !view ? <ApiLoading label={t('admin.loading')} /> : null}
          {view ? dbCharts() : null}
        </>
      ) : null}
      {tab === 'llm' || tab === 'cost' ? <LlmCharts devUser={devUser} range={range} group={llmGroup} kind={tab} labels={labelsOf} /> : null}
      {tab === 'feedback' ? <FeedbackCharts devUser={devUser} range={range} labels={labelsOf} /> : null}
    </div>
  );
}
