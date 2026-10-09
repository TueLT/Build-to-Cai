import React from 'react';
import type { AdminAgentStatView } from '../../../api/client';
import { formatDuration, Sparkline, successRate } from '../agentStats';
import { tr } from './i18n';
import './stats.css';

function Kpi({ label, value, sub, tone }: { label: string; value: React.ReactNode; sub?: string; tone?: 'warn' | 'bad' }) {
  return (
    <div className={`tp-kpi${tone ? ` ${tone}` : ''}`} title={sub}>
      <span className="tp-kpi-label">{label}</span>
      <b className="tp-kpi-value">{value}</b>
      {sub ? <small className="tp-kpi-sub">{sub}</small> : null}
    </div>
  );
}

/** Dải số liệu đầu màn: version, quy mô Template và hoạt động 24 giờ (số hoạt động chỉ có khi người xem có `admin.view`). */
export function TemplateKpiStrip({ version, counts, stats, locale }: {
  version: number;
  counts: { agents: number; corpora: number; tools: number };
  stats: AdminAgentStatView[] | null;
  locale: string;
}) {
  const total = stats?.reduce((sum, item) => sum + item.runs, 0) ?? 0;
  const succeeded = stats?.reduce((sum, item) => sum + item.succeeded, 0) ?? 0;
  const failed = stats?.reduce((sum, item) => sum + item.failed, 0) ?? 0;
  const waiting = stats?.reduce((sum, item) => sum + item.waiting_approvals, 0) ?? 0;
  const rate = successRate({ succeeded, failed });
  return (
    <section className="tp-kpis" aria-label={tr('Tổng quan Template')}>
      <Kpi label={tr('Version')} value={`v${version}`} sub={tr('Mỗi lần lưu tạo version mới')} />
      <Kpi label={tr('Agent · Kho · Công cụ')} value={`${counts.agents} · ${counts.corpora} · ${counts.tools}`} sub={tr('Trong Template hiện hành')} />
      {stats ? (
        <>
          <Kpi label={tr('Chạy 24h')} value={total.toLocaleString(locale)}
            sub={rate === null ? tr('Chưa có lượt chạy nào kết thúc') : tr('{{rate}}% thành công', { rate: rate.toLocaleString(locale) })} />
          <Kpi label={tr('Lỗi 24h')} value={failed.toLocaleString(locale)} tone={failed ? 'bad' : undefined} sub={tr('Của mọi agent trong org')} />
          <Kpi label={tr('Chờ duyệt')} value={waiting.toLocaleString(locale)} tone={waiting ? 'warn' : undefined} sub={tr('Theo trạng thái hiện tại')} />
        </>
      ) : null}
    </section>
  );
}

/** Năm số liệu 24 giờ của agent đang xem, đặt dưới tiêu đề của form. */
export function AgentStatRow({ stat, locale }: { stat: AdminAgentStatView; locale: string }) {
  const rate = successRate(stat);
  const items: [string, string][] = [
    [tr('Lượt chạy 24 giờ'), stat.runs.toLocaleString(locale)],
    [tr('Thành công'), rate === null ? '—' : `${rate.toLocaleString(locale)}%`],
    [tr('Thời lượng trung vị'), formatDuration(stat.p50_duration_ms, locale)],
    [tr('Lỗi'), stat.failed.toLocaleString(locale)],
    [tr('Phê duyệt chờ'), stat.waiting_approvals.toLocaleString(locale)],
  ];
  return (
    <dl className="tp-statrow" aria-label={tr('Số liệu 24 giờ của agent này')}>
      {items.map(([label, value]) => (
        <div className="tp-stat" key={label}><dt>{label}</dt><dd>{value}</dd></div>
      ))}
    </dl>
  );
}

/** Thẻ "Tác động" ở cột phải: lượt chạy theo giờ của agent đang xem và lưu ý về hiệu lực của version mới. */
export function AgentImpactCard({ agentId, stat }: { agentId: string; stat: AdminAgentStatView }) {
  return (
    <div className="tp-impact">
      <h3 className="hist-h">{tr('Tác động của {{id}}', { id: agentId })}</h3>
      <div className="tp-spark"><Sparkline values={stat.hourly} label={tr('Số lượt chạy theo giờ trong 24 giờ qua')} /></div>
      <div className="tp-spark-axis"><span>{tr('24 giờ trước')}</span><span>{tr('Lượt chạy theo giờ')}</span><span>{tr('Bây giờ')}</span></div>
      <p className="help">{tr('Lưu sẽ tạo Template version mới. Lượt chạy đang chạy giữ cấu hình đã pin; cuộc trò chuyện mới dùng bản mới.')}</p>
    </div>
  );
}
