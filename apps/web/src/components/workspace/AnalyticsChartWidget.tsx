import React, { useState } from 'react';
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  type TooltipValueType,
} from 'recharts';
import {
  salesDynamicsData,
  keyMetricSummaries,
  MonthlyDataPoint,
} from '../../data/mockAnalyticsData';
import { MorphIcon } from '../common/MorphIcon';
import { MockDataBadge } from '../common/MockDataBadge';
import {
  TrendingUp,
  BarChart3,
  Users,
  DollarSign,
  ShoppingCart,
  CheckCircle2,
  Calendar,
  Layers,
} from 'lucide';

interface AnalyticsChartWidgetProps {
  initialTab?: 'sales' | 'users' | 'overview';
  initialYear?: '2021' | '2022';
  theme?: 'light' | 'dark';
}

export const AnalyticsChartWidget: React.FC<AnalyticsChartWidgetProps> = ({
  initialTab = 'sales',
  initialYear = '2022',
}) => {
  const [activeTab, setActiveTab] = useState<'sales' | 'users' | 'overview'>(initialTab);
  const [selectedYear, setSelectedYear] = useState<'2021' | '2022'>(initialYear);

  const data: MonthlyDataPoint[] = salesDynamicsData[selectedYear];

  const formatCurrency = (val: number) => {
    return val >= 1000 ? `$${(val / 1000).toFixed(0)}k` : `$${val}`;
  };

  const formatNumber = (val: number) => {
    return val >= 1000 ? `${(val / 1000).toFixed(1)}k` : `${val}`;
  };

  return (
    <div className="w-full max-w-2xl bg-[var(--card)] border border-[var(--border)] rounded-xl shadow-sm overflow-hidden my-3">
      {/* Header bar */}
      <div className="px-4 py-3 border-b border-[var(--border)] flex flex-wrap items-center justify-between gap-2 bg-[var(--sidebar)]">
        <div className="flex items-center gap-2">
          <div className="w-7 h-7 rounded-lg bg-[var(--blue-soft)] text-[var(--blue)] flex items-center justify-center flex-none">
            <MorphIcon icon={BarChart3} size={16} />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h4 className="text-xs font-semibold text-[var(--foreground)] tracking-tight">
                Executive Analytics & Live Telemetry
              </h4>
              <MockDataBadge reason="Chưa có route /api/v1/analytics; số liệu dưới đây là dữ liệu tĩnh minh hoạ." />
            </div>
            <p className="text-[11px] text-[var(--muted-foreground)]">
              Dữ liệu minh hoạ cho bản demo, chưa nối API analytics thật.
            </p>
          </div>
        </div>

        {/* Year toggle */}
        <div className="flex items-center bg-[var(--background)] p-0.5 rounded-lg border border-[var(--border)] text-[11px]">
          <button
            type="button"
            onClick={() => setSelectedYear('2021')}
            className={`px-2 py-1 rounded font-medium transition-colors ${
              selectedYear === '2021'
                ? 'bg-[var(--secondary)] text-[var(--foreground)] shadow-xs'
                : 'text-[var(--muted-foreground)] hover:text-[var(--foreground)]'
            }`}
          >
            2021
          </button>
          <button
            type="button"
            onClick={() => setSelectedYear('2022')}
            className={`px-2 py-1 rounded font-medium transition-colors ${
              selectedYear === '2022'
                ? 'bg-[var(--secondary)] text-[var(--foreground)] shadow-xs'
                : 'text-[var(--muted-foreground)] hover:text-[var(--foreground)]'
            }`}
          >
            2022 (YTD)
          </button>
        </div>
      </div>

      {/* Metric Cards row */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 p-3 bg-[var(--background)] border-b border-[var(--border)]">
        {keyMetricSummaries.map((metric) => (
          <div
            key={metric.id}
            className="p-2.5 rounded-lg bg-[var(--card)] border border-[var(--border)] flex flex-col justify-between"
          >
            <div className="flex items-center justify-between text-[11px] text-[var(--muted-foreground)]">
              <span>{metric.label}</span>
              {metric.id === 'revenue' && <MorphIcon icon={DollarSign} size={13} className="text-[var(--blue)]" />}
              {metric.id === 'orders' && <MorphIcon icon={ShoppingCart} size={13} className="text-[var(--purple)]" />}
              {metric.id === 'approved' && <MorphIcon icon={CheckCircle2} size={13} className="text-[var(--green)]" />}
              {metric.id === 'users' && <MorphIcon icon={Users} size={13} className="text-[var(--amber)]" />}
            </div>
            <div className="mt-1 flex items-baseline justify-between">
              <span className="text-sm sm:text-base font-bold text-[var(--foreground)]">
                {metric.value}
              </span>
              <span className="text-[10px] font-semibold text-emerald-600 dark:text-emerald-400 bg-emerald-50 dark:bg-emerald-950/30 px-1 py-0.2 rounded">
                {metric.change}
              </span>
            </div>
          </div>
        ))}
      </div>

      {/* Tabs navigation */}
      <div className="px-3 pt-2.5 flex items-center gap-1.5 border-b border-[var(--border)]/60 bg-[var(--card)]">
        <button
          type="button"
          onClick={() => setActiveTab('sales')}
          className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium border-b-2 transition-colors ${
            activeTab === 'sales'
              ? 'border-[var(--blue)] text-[var(--blue)]'
              : 'border-transparent text-[var(--muted-foreground)] hover:text-[var(--foreground)]'
          }`}
        >
          <MorphIcon icon={TrendingUp} size={14} />
          <span>Biến động doanh số (Sales)</span>
        </button>

        <button
          type="button"
          onClick={() => setActiveTab('users')}
          className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium border-b-2 transition-colors ${
            activeTab === 'users'
              ? 'border-[var(--blue)] text-[var(--blue)]'
              : 'border-transparent text-[var(--muted-foreground)] hover:text-[var(--foreground)]'
          }`}
        >
          <MorphIcon icon={Users} size={14} />
          <span>Hoạt động người dùng (Activity)</span>
        </button>

        <button
          type="button"
          onClick={() => setActiveTab('overview')}
          className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium border-b-2 transition-colors ${
            activeTab === 'overview'
              ? 'border-[var(--blue)] text-[var(--blue)]'
              : 'border-transparent text-[var(--muted-foreground)] hover:text-[var(--foreground)]'
          }`}
        >
          <MorphIcon icon={Layers} size={14} />
          <span>Tóm tắt chỉ số</span>
        </button>
      </div>

      {/* Chart Canvas Area */}
      <div className="p-3 bg-[var(--card)]">
        {activeTab === 'sales' && (
          <div>
            <div className="flex items-center justify-between mb-2">
              <span className="text-[11px] text-[var(--muted-foreground)] font-medium">
                Doanh số qua các tháng năm {selectedYear} ($ USD)
              </span>
              <span className="text-[11px] text-[var(--foreground)] font-semibold">
                Đỉnh: $145,000 | TB: $108,500/tháng
              </span>
            </div>
            <div className="w-full h-52">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={data} margin={{ top: 8, right: 10, left: -20, bottom: 0 }}>
                  <defs>
                    <linearGradient id="salesGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#3b82f6" stopOpacity={0.4} />
                      <stop offset="95%" stopColor="#3b82f6" stopOpacity={0.0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="currentColor" className="text-zinc-200 dark:text-zinc-800" />
                  <XAxis
                    dataKey="month"
                    tick={{ fontSize: 11, fill: 'currentColor' }}
                    className="text-zinc-500 dark:text-zinc-400"
                    axisLine={false}
                    tickLine={false}
                  />
                  <YAxis
                    tickFormatter={formatCurrency}
                    tick={{ fontSize: 10, fill: 'currentColor' }}
                    className="text-zinc-500 dark:text-zinc-400"
                    axisLine={false}
                    tickLine={false}
                  />
                  <Tooltip
                    formatter={(val: TooltipValueType | undefined) => [val != null ? `$${Number(val).toLocaleString()}` : '$0', 'Doanh số']}
                    labelFormatter={(label: React.ReactNode) => `Tháng: ${label} (${selectedYear})`}
                    contentStyle={{
                      backgroundColor: 'var(--card)',
                      borderColor: 'var(--border)',
                      borderRadius: '8px',
                      fontSize: '12px',
                      boxShadow: '0 4px 12px rgba(0,0,0,0.1)',
                    }}
                  />
                  <Area
                    type="monotone"
                    dataKey="sales"
                    stroke="#3b82f6"
                    strokeWidth={2.5}
                    fillOpacity={1}
                    fill="url(#salesGrad)"
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}

        {activeTab === 'users' && (
          <div>
            <div className="flex items-center justify-between mb-2">
              <span className="text-[11px] text-[var(--muted-foreground)] font-medium">
                Người dùng hoạt động & Phiên làm việc năm {selectedYear}
              </span>
              <span className="text-[11px] text-[var(--foreground)] font-semibold">
                Tổng phiên: ~330,000
              </span>
            </div>
            <div className="w-full h-52">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={data} margin={{ top: 8, right: 10, left: -20, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="currentColor" className="text-zinc-200 dark:text-zinc-800" />
                  <XAxis
                    dataKey="month"
                    tick={{ fontSize: 11, fill: 'currentColor' }}
                    className="text-zinc-500 dark:text-zinc-400"
                    axisLine={false}
                    tickLine={false}
                  />
                  <YAxis
                    tickFormatter={formatNumber}
                    tick={{ fontSize: 10, fill: 'currentColor' }}
                    className="text-zinc-500 dark:text-zinc-400"
                    axisLine={false}
                    tickLine={false}
                  />
                  <Tooltip
                    formatter={(val: TooltipValueType | undefined, name: string | number | undefined) => [
                      val != null ? Number(val).toLocaleString() : '0',
                      name === 'users' ? 'Người dùng hoạt động' : 'Số phiên làm việc',
                    ]}
                    labelFormatter={(label: React.ReactNode) => `Tháng: ${label} (${selectedYear})`}
                    contentStyle={{
                      backgroundColor: 'var(--card)',
                      borderColor: 'var(--border)',
                      borderRadius: '8px',
                      fontSize: '12px',
                      boxShadow: '0 4px 12px rgba(0,0,0,0.1)',
                    }}
                  />
                  <Bar dataKey="users" fill="#10b981" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="sessions" fill="#6366f1" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}

        {activeTab === 'overview' && (
          <div className="space-y-2 py-1">
            <div className="p-2.5 rounded-lg border border-[var(--border)] bg-[var(--sidebar)] flex items-center justify-between">
              <div>
                <strong className="text-xs text-[var(--foreground)] block">
                  Tăng trưởng doanh thu trung bình tháng
                </strong>
                <span className="text-[11px] text-[var(--muted-foreground)]">
                  Tốc độ tăng trưởng đạt +14.2% mỗi quý trong năm {selectedYear}
                </span>
              </div>
              <span className="text-sm font-bold text-emerald-600 dark:text-emerald-400">
                +14.2% MoM
              </span>
            </div>

            <div className="p-2.5 rounded-lg border border-[var(--border)] bg-[var(--sidebar)] flex items-center justify-between">
              <div>
                <strong className="text-xs text-[var(--foreground)] block">
                  Tỷ lệ chuyển đổi đơn hàng & duyệt tự động
                </strong>
                <span className="text-[11px] text-[var(--muted-foreground)]">
                  1,180 / 1,240 yêu cầu được tác tử tự động phê duyệt an toàn
                </span>
              </div>
              <span className="text-sm font-bold text-[var(--blue)]">
                95.1% Success
              </span>
            </div>

            <div className="p-2.5 rounded-lg border border-[var(--border)] bg-[var(--sidebar)] flex items-center justify-between">
              <div>
                <strong className="text-xs text-[var(--foreground)] block">
                  Lưu lượng tương tác tác tử (Prompt Sessions)
                </strong>
                <span className="text-[11px] text-[var(--muted-foreground)]">
                  Mức độ gắn kết cao với trung bình 3.2 phiên/người dùng mỗi ngày
                </span>
              </div>
              <span className="text-sm font-bold text-purple-600 dark:text-purple-400">
                30.4k Sessions
              </span>
            </div>
          </div>
        )}
      </div>

      {/* Footer key takeaway */}
      <div className="px-4 py-2 bg-[var(--sidebar)] border-t border-[var(--border)] flex items-center justify-between text-[11px] text-[var(--muted-foreground)]">
        <span className="flex items-center gap-1">
          <MorphIcon icon={Calendar} size={12} />
          Dữ liệu minh hoạ, không phản ánh thời gian thực
        </span>
        <span className="font-medium text-[var(--foreground)]">
          Được tổng hợp bởi Tác tử Nova & Atlas
        </span>
      </div>
    </div>
  );
};
