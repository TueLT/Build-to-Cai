import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { ChevronLeft, ChevronRight } from 'lucide';
import { getUsageReport, type UsageReportView, type UsageState } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { useAccessFlag } from '../../api/useAccess';
import { useDirectory } from '../../api/useDirectory';
import { formatDateTime, uiLocale } from '../../lib/locale';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { InlineAlert } from '../common/InlineAlert';
import { LoadingRegion } from '../common/Loading';
import { MorphIcon } from '../common/MorphIcon';
import { sectionClass, sectionHeadingClass } from '../workspace/AgentFormParts';
import { AreaChart, Legend, type ChartSeries } from '../workspace/AreaChart';

/** Chi phí và hạn mức: cùng quyền `admin.view` với dashboard Quản trị (`/me/access`, Spec 140 PR 8b). */
export function useUsageAccess(devUser: string): boolean | null {
  return useAccessFlag(devUser, 'admin');
}

const TONE: Record<UsageState, string> = { ok: 'green', warning: 'amber', reached: 'red', exhausted: 'red', unlimited: '' };
const TH = 'text-left font-medium text-xs whitespace-nowrap text-[var(--muted-foreground)] py-2 px-3 border-b border-[var(--border)]';
const TD = 'py-2 px-3 align-middle whitespace-nowrap tabular-nums';

/** `YYYY-MM` lùi/tiến `delta` tháng. */
function shiftMonth(month: string, delta: number): string {
  const [year, value] = month.split('-').map(Number);
  const date = new Date(Date.UTC(year, value - 1 + delta, 1));
  return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, '0')}`;
}

function monthLabel(month: string, language: string): string {
  const [year, value] = month.split('-').map(Number);
  return new Intl.DateTimeFormat(language, { month: 'long', year: 'numeric', timeZone: 'UTC' })
    .format(new Date(Date.UTC(year, value - 1, 1)));
}

function usd(value: number, language: string, digits = 2): string {
  return new Intl.NumberFormat(language, { style: 'currency', currency: 'USD', minimumFractionDigits: digits,
    maximumFractionDigits: Math.max(digits, value > 0 && value < 0.01 ? 4 : 2) }).format(value);
}

function count(value: number, language: string): string {
  return new Intl.NumberFormat(language, { notation: value >= 100_000 ? 'compact' : 'standard', maximumFractionDigits: 1 })
    .format(value);
}

/**
 * Mục "Sử dụng" của Cài đặt (Spec 122 §5): chi phí model của tháng (UTC) theo hạn mức của tổ chức, theo ngày, model, mục
 * đích, space và các lượt chạy tốn nhất. Hạn mức chỉ tính chi phí trên khóa của nền tảng; khóa riêng của tổ chức (Nhà cung
 * cấp model) chỉ được đo. Chỉ admin (`admin.view`) thấy mục này.
 */
export function UsageSettings({ devUser }: { devUser: string }) {
  const { t, i18n } = useTranslation();
  const [month, setMonth] = useState<string | null>(null);
  const report = useApiResource((signal) => getUsageReport(month, { devUser, signal }), [devUser, month], undefined,
    `settings:usage:${devUser}:${month ?? 'current'}`);
  const view = report.data;
  if (!view) {
    return report.error ? <ApiErrorBanner error={report.error} onRetry={report.reload} />
      : <LoadingRegion loading label={t('settings.loading')} />;
  }
  const language = i18n.language;
  const shown = view.month;
  return (
    <div className="max-w-3xl space-y-8">
      <section className={sectionClass} aria-label={t('settings.usage.title')}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className={sectionHeadingClass}>{t('settings.usage.title')}</h3>
          <div className="flex items-center gap-1" role="group" aria-label={t('settings.usage.monthPicker')}>
            <button type="button" className="btn ghost" aria-label={t('settings.usage.previousMonth')}
              onClick={() => setMonth(shiftMonth(shown, -1))}>
              <MorphIcon icon={ChevronLeft} size={16} />
            </button>
            <span className="min-w-[9rem] text-center text-sm font-medium capitalize" aria-live="polite">
              {monthLabel(shown, language)}
            </span>
            <button type="button" className="btn ghost" aria-label={t('settings.usage.nextMonth')} disabled={view.current}
              onClick={() => setMonth(view.current ? null : shiftMonth(shown, 1))}>
              <MorphIcon icon={ChevronRight} size={16} />
            </button>
          </div>
        </div>
        <p className="text-xs text-[var(--muted-foreground)]">
          {t(view.scope === 'tenant' ? 'settings.usage.introTenant' : 'settings.usage.introSpace')}
        </p>
        <LimitCard view={view} />
      </section>
      <DailyChart view={view} />
      <Breakdown view={view} />
      {view.prices_as_of && (
        <p className="text-xs text-[var(--muted-foreground)]">
          {t('settings.usage.pricesAsOf', { date: view.prices_as_of })}
        </p>
      )}
    </div>
  );
}

function LimitCard({ view }: { view: UsageReportView }) {
  const { t, i18n } = useTranslation();
  const language = i18n.language;
  const cap = view.cap_usd;
  // Hạn mức 0 (owner chặn hẳn khóa nền tảng) là đã dùng hết: thanh đầy.
  const percent = cap == null ? 0 : cap === 0 ? 100 : Math.min(100, (view.spent_usd / cap) * 100);
  const resets = new Intl.DateTimeFormat(uiLocale(language), { day: 'numeric', month: 'numeric', year: 'numeric',
    timeZone: 'UTC' }).format(new Date(view.period_end));
  return (
    <div className="space-y-3 rounded-xl border border-[var(--border)] bg-[var(--background)] p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="text-2xl font-semibold tabular-nums">
          {usd(view.spent_usd, language)}
          {cap != null && <span className="text-base font-normal text-[var(--muted-foreground)]"> / {usd(cap, language)}</span>}
        </p>
        <span className={`badge ${TONE[view.state]}`}>{t(`settings.usage.state.${view.state}`)}</span>
      </div>
      {cap != null && (
        <div className="h-2 w-full overflow-hidden rounded-full bg-[var(--secondary)]" role="progressbar"
          aria-label={t('settings.usage.progressLabel')} aria-valuemin={0} aria-valuemax={100}
          aria-valuenow={Math.round(percent)} aria-valuetext={t('settings.usage.progressText', {
            spent: usd(view.spent_usd, language), cap: usd(cap, language) })}>
          <div className="h-full rounded-full transition-[width]" style={{
            width: `${percent}%`,
            background: view.state === 'ok' ? 'var(--green)' : view.state === 'warning' ? 'var(--amber)' : 'var(--red)',
          }} />
        </div>
      )}
      <p className="text-sm">
        {cap == null ? t('settings.usage.unlimited')
          : t('settings.usage.capExplain', { cap: usd(cap, language), percent: view.warning_percent })}
        {' '}
        {view.current && cap != null && t('settings.usage.resets', { when: resets })}
      </p>
      {view.byok_usd > 0 && (
        <p className="text-xs text-[var(--muted-foreground)]">
          {t('settings.usage.byok', { amount: usd(view.byok_usd, language) })}
        </p>
      )}
      {view.current && (view.state === 'reached' || view.state === 'exhausted') && (
        <InlineAlert severity="error" action={view.scope === 'tenant'
          ? <Link className="btn" to="/settings/providers">{t('settings.usage.addKey')}</Link> : undefined}>
          {t(view.state === 'exhausted' ? 'settings.usage.exhaustedAlert' : 'settings.usage.reachedAlert',
            { grace: usd(view.grace_usd ?? 0, language) })}
        </InlineAlert>
      )}
      {view.current && view.state === 'warning' && (
        <InlineAlert severity="warning">{t('settings.usage.warningAlert', { percent: Math.round(percent) })}</InlineAlert>
      )}
    </div>
  );
}

function DailyChart({ view }: { view: UsageReportView }) {
  const { t, i18n } = useTranslation();
  const title = t('settings.usage.daily');
  const series: ChartSeries[] = [
    { key: 'platform', label: t('settings.usage.billing.platform'), color: 'var(--chart-1)',
      values: view.daily.map((day) => day.platform_usd) },
    ...(view.daily.some((day) => day.byok_usd > 0) ? [{ key: 'byok', label: t('settings.usage.billing.byok'),
      color: 'var(--chart-3)', values: view.daily.map((day) => day.byok_usd) }] : []),
  ];
  const labels = view.daily.map((day) => new Intl.DateTimeFormat(i18n.language, { day: 'numeric', month: 'short',
    timeZone: 'UTC' }).format(new Date(`${day.date}T00:00:00Z`)));
  return (
    <section className={sectionClass} aria-label={title}>
      <h3 className={sectionHeadingClass}>{title}</h3>
      <div className="rounded-xl border border-[var(--border)] bg-[var(--background)] p-4">
        <Legend series={series} align="start" />
        <div className="mt-2">
          <AreaChart series={series} xLabels={labels} ariaLabel={title} yLabel="USD"
            formatY={(value) => `$${Math.round(value * 1000) / 1000}`} />
        </div>
      </div>
    </section>
  );
}

function Table({ label, headers, children, empty }: {
  label: string; headers: string[]; children: React.ReactNode; empty: boolean;
}) {
  const { t } = useTranslation();
  // Vùng cuộn (focus được bằng bàn phím) mang tên của bảng; section không đặt tên để không thành hai landmark trùng tên.
  return (
    <section className={sectionClass}>
      <h3 className={sectionHeadingClass}>{label}</h3>
      <div className="overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--background)]">
        <div className="table-scroll overflow-x-auto" tabIndex={0} role="region" aria-label={label}>
          <table className="w-full border-collapse text-xs" style={{ minWidth: Math.max(headers.length * 110, 520) }}>
            <thead>
              <tr className="bg-[var(--sidebar)]">
                {headers.map((header, index) => (
                  <th key={header} scope="col" className={`${TH} ${index > 0 ? 'text-right' : ''}`}>{header}</th>
                ))}
              </tr>
            </thead>
            <tbody>{children}</tbody>
          </table>
        </div>
        {empty && <p className="p-6 text-center text-xs text-[var(--muted-foreground)]">{t('settings.usage.empty')}</p>}
      </div>
    </section>
  );
}

function Breakdown({ view }: { view: UsageReportView }) {
  const { t, i18n } = useTranslation();
  const { agents } = useDirectory();
  const agentName = (id: string) => agents.find((agent) => agent.agent_id === id)?.name ?? id;
  const language = i18n.language;
  const tokens = (row: { input_tokens: number; cached_input_tokens: number }) =>
    row.cached_input_tokens ? t('settings.usage.tokensCached', { total: count(row.input_tokens, language),
      cached: count(row.cached_input_tokens, language) }) : count(row.input_tokens, language);
  const row = 'border-b border-[var(--border)] last:border-b-0';
  return (
    <>
      <Table label={t('settings.usage.byModel')} empty={!view.by_model.length} headers={[
        t('settings.usage.columns.model'), t('settings.usage.columns.calls'), t('settings.usage.columns.input'),
        t('settings.usage.columns.output'), t('settings.usage.columns.cost')]}>
        {view.by_model.map((item) => (
          <tr key={`${item.provider}/${item.model}/${item.billing}`} className={row}>
            <td className={`${TD} text-left`}>
              <span className="font-medium">{item.model}</span>
              <span className="ml-2 text-[var(--muted-foreground)]">{t(`settings.usage.billing.${item.billing}`)}</span>
              {item.unpriced_calls > 0 && (
                <span className="ml-2 badge amber" title={t('settings.usage.unpricedHint')}>{t('settings.usage.unpriced')}</span>
              )}
            </td>
            <td className={`${TD} text-right`}>{count(item.calls, language)}</td>
            <td className={`${TD} text-right`}>{tokens(item)}</td>
            <td className={`${TD} text-right`}>{count(item.output_tokens, language)}</td>
            <td className={`${TD} text-right`}>{usd(item.cost_usd, language)}</td>
          </tr>
        ))}
      </Table>
      <Table label={t('settings.usage.byPurpose')} empty={!view.by_purpose.length} headers={[
        t('settings.usage.columns.purpose'), t('settings.usage.columns.calls'), t('settings.usage.columns.input'),
        t('settings.usage.columns.output'), t('settings.usage.columns.cost')]}>
        {view.by_purpose.map((item) => (
          <tr key={item.purpose} className={row}>
            <td className={`${TD} text-left`}>{t(`settings.usage.purpose.${item.purpose}`)}</td>
            <td className={`${TD} text-right`}>{count(item.calls, language)}</td>
            <td className={`${TD} text-right`}>{tokens(item)}</td>
            <td className={`${TD} text-right`}>{count(item.output_tokens, language)}</td>
            <td className={`${TD} text-right`}>{usd(item.cost_usd, language)}</td>
          </tr>
        ))}
      </Table>
      {view.scope === 'tenant' && view.by_org.length > 1 && (
        <Table label={t('settings.usage.bySpace')} empty={false} headers={[
          t('settings.usage.columns.space'), t('settings.usage.columns.calls'), t('settings.usage.columns.cost')]}>
          {view.by_org.map((item) => (
            <tr key={item.org_id} className={row}>
              <td className={`${TD} text-left`}>
                {item.org_id === view.billing_org_id ? t('settings.usage.rootOrg', { name: item.name }) : item.name}
              </td>
              <td className={`${TD} text-right`}>{count(item.calls, language)}</td>
              <td className={`${TD} text-right`}>{usd(item.cost_usd, language)}</td>
            </tr>
          ))}
        </Table>
      )}
      <Table label={t('settings.usage.topRuns')} empty={!view.top_runs.length} headers={[
        t('settings.usage.columns.agent'), t('settings.usage.columns.started'), t('settings.usage.columns.status'),
        t('settings.usage.columns.cost')]}>
        {view.top_runs.map((item) => (
          <tr key={item.run_id} className={row}>
            <td className={`${TD} text-left`} title={item.run_id}>{agentName(item.agent_id)}</td>
            <td className={`${TD} text-right`}>{formatDateTime(item.created_at, language)}</td>
            <td className={`${TD} text-right`}>{t(`labels.runStatus.${item.status}`, { defaultValue: item.status })}</td>
            <td className={`${TD} text-right`}>{usd(item.cost_usd, language)}</td>
          </tr>
        ))}
      </Table>
    </>
  );
}
