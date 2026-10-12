import { getAdminAgentStats, type AdminAgentStatView } from '../../api/client';
import { maxOf } from '../../lib/numbers';
import { useApiResource } from '../../api/useApiResource';

/** Số liệu 24 giờ theo agent (Spec 062). Lỗi (vd. thiếu `admin.view`) thì `byAgent` rỗng, nơi dùng tự ẩn phần số liệu. */
export function useAgentStats(devUser: string) {
  const stats = useApiResource((signal) => getAdminAgentStats({ devUser, signal }), [devUser], undefined, `admin:agent-stats:${devUser}`);
  const byAgent: Record<string, AdminAgentStatView> = {};
  for (const item of stats.data?.agents ?? []) byAgent[item.agent_id] = item;
  const zeros = () => Array<number>(24).fill(0);
  return {
    byAgent, loading: stats.loading, failed: Boolean(stats.error), reload: stats.reload,
    hourly: stats.data?.hourly ?? zeros(), hourlyFailed: stats.data?.hourly_failed ?? zeros(),
  };
}

export const EMPTY_STAT = (agentId: string): AdminAgentStatView => ({
  agent_id: agentId, runs: 0, succeeded: 0, failed: 0, waiting_approvals: 0, p50_duration_ms: null, hourly: Array(24).fill(0),
});

/** Tỷ lệ thành công trên các run đã kết thúc (thành công hoặc lỗi); null khi chưa có run nào kết thúc. */
export function successRate(stat: Pick<AdminAgentStatView, 'succeeded' | 'failed'>): number | null {
  const done = stat.succeeded + stat.failed;
  return done ? Math.round((stat.succeeded / done) * 1000) / 10 : null;
}

/** Độ trễ cho bảng thống kê: "850 ms", "1,2 s" (số theo ngôn ngữ đang chọn). Khác `formatElapsed` (runTree.ts) cho thời lượng chạy. */
export function formatLatency(ms: number | null | undefined, locale: string): string {
  if (ms === null || ms === undefined) return '—';
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toLocaleString(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 })} s`;
}

/** Biểu đồ đường nhỏ cho chuỗi số theo giờ; màu theo `currentColor` của nơi dùng. */
export function Sparkline({ values, label, height = 34 }: { values: number[]; label: string; height?: number }) {
  const width = 240;
  const max = maxOf(values, 1);
  const step = values.length > 1 ? width / (values.length - 1) : width;
  const points = values.map((value, index) => `${(index * step).toFixed(1)},${(height - 3 - (value / max) * (height - 8)).toFixed(1)}`);
  const last = points[points.length - 1]?.split(',') ?? ['0', String(height)];
  return (
    <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" role="img" aria-label={label} style={{ width: '100%', height, display: 'block' }}>
      <polygon points={`0,${height} ${points.join(' ')} ${width},${height}`} fill="currentColor" opacity="0.12" />
      <polyline points={points.join(' ')} fill="none" stroke="currentColor" strokeWidth="1.6" vectorEffect="non-scaling-stroke" />
      <circle cx={last[0]} cy={last[1]} r="2.6" fill="currentColor" />
    </svg>
  );
}
