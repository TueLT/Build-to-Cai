import { useEffect, useRef, useState } from 'react';
import { maxOf } from '../../lib/numbers';

export interface ChartSeries {
  key: string;
  label: string;
  color: string;
  /** `null` = không có số liệu ở khoảng đó: đường bị ngắt thay vì rơi xuống 0. */
  values: (number | null)[];
}

/** Màu theo thứ tự cho nhiều chuỗi (agent); toàn bộ là biến theme (`--chart-5..8` ở styles.css có bản sáng và tối). */
export const SERIES_COLORS = ['var(--chart-1)', 'var(--chart-2)', 'var(--chart-3)', 'var(--chart-4)', 'var(--chart-5)', 'var(--chart-6)', 'var(--chart-7)', 'var(--chart-8)'];

const DEFAULT_WIDTH = 520;

function niceMax(value: number): number {
  if (value <= 4) return 4;
  const rough = value / 4;
  const pow = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map((m) => m * pow).find((m) => m >= rough) ?? pow * 10;
  return step * 4;
}

/** Tách một chuỗi có chỗ trống thành các đoạn liền nhau (mỗi đoạn là danh sách [chỉ số, giá trị]). */
function segments(values: (number | null)[]): [number, number][][] {
  const out: [number, number][][] = [];
  let current: [number, number][] = [];
  values.forEach((value, index) => {
    if (value === null || value === undefined) {
      if (current.length) out.push(current);
      current = [];
    } else current.push([index, value]);
  });
  if (current.length) out.push(current);
  return out;
}

/**
 * Biểu đồ đường/vùng nhiều chuỗi kiểu Monitoring của LangSmith: lưới đứt nét hai chiều, trục y chia 4 vạch có nhãn và có tiêu
 * đề xoay dọc, trục x theo `xLabels` (cách đều). Trục y chỉ là bội của bước làm tròn lên so với giá trị lớn nhất (hoặc `yMax`).
 * Nhãn trục x không chồng nhau: thẻ hẹp hoặc nhiều điểm thì chỉ vẽ mỗi `step` nhãn (bảng cho trình đọc màn hình vẫn đủ).
 */
export function AreaChart({ series, xLabels, height = 260, ariaLabel, yLabel, yMax, formatY, fill = false }: {
  series: ChartSeries[]; xLabels: string[]; height?: number; ariaLabel: string; yLabel?: string; yMax?: number;
  formatY?: (value: number) => string; fill?: boolean;
}) {
  // Vẽ theo bề rộng thật của thẻ (không co giãn chữ): đo bằng ResizeObserver, chưa đo được thì dùng bề rộng mặc định.
  const ref = useRef<SVGSVGElement>(null);
  const [width, setWidth] = useState(DEFAULT_WIDTH);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(() => { const next = Math.round(el.getBoundingClientRect().width); if (next > 120) setWidth(next); });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  const pad = { left: yLabel ? 62 : 44, right: 12, top: 10, bottom: 24 };
  const points = maxOf(series.map((item) => item.values.length), 2);
  const peak = maxOf(series.flatMap((item) => item.values.filter((value): value is number => value !== null)), 0);
  const max = yMax ?? niceMax(peak);
  const innerW = width - pad.left - pad.right;
  // Ước lượng bề rộng nhãn (chữ 12px ≈ 7px/ký tự) cộng khoảng cách, đủ chỗ thì vẽ mọi nhãn.
  const labelWidth = Math.max(0, ...xLabels.map((label) => label.length)) * 7 + 12;
  const step = Math.max(1, Math.ceil((xLabels.length * labelWidth) / Math.max(innerW, 1)));
  const innerH = height - pad.top - pad.bottom;
  const x = (index: number) => pad.left + (index / (points - 1)) * innerW;
  const y = (value: number) => pad.top + innerH - (Math.min(value, max) / max) * innerH;
  const ticks = [0, 1, 2, 3, 4].map((step) => (max / 4) * step);
  const format = formatY ?? ((value: number) => String(Math.round(value * 100) / 100));
  return (
    // `relative`: bảng số liệu `sr-only` bên dưới là absolute; không có gốc định vị thì nó nằm theo cả trang và kéo dài vùng cuộn của trang.
    <div className="relative">
    <svg ref={ref} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={ariaLabel} style={{ width: '100%', height, display: 'block' }}>
      {ticks.map((tick) => (
        <g key={tick}>
          <line x1={pad.left} x2={width - pad.right} y1={y(tick)} y2={y(tick)} stroke="var(--border)" strokeWidth="1" strokeDasharray="3 4" />
          <text x={pad.left - 8} y={y(tick) + 4} textAnchor="end" fontSize="12" fill="var(--muted-foreground)">{format(tick)}</text>
        </g>
      ))}
      {xLabels.map((label, index) => {
        if (index % step !== 0) return null;
        const lx = pad.left + (index / Math.max(xLabels.length - 1, 1)) * innerW;
        return (
          <g key={`${label}-${index}`}>
            <line x1={lx} x2={lx} y1={pad.top} y2={pad.top + innerH} stroke="var(--border)" strokeWidth="1" strokeDasharray="3 4" />
            <text x={lx} y={height - 6} textAnchor={index === 0 ? 'start' : index === xLabels.length - 1 ? 'end' : 'middle'} fontSize="12" fill="var(--muted-foreground)">{label}</text>
          </g>
        );
      })}
      {yLabel ? <text transform={`translate(13 ${pad.top + innerH / 2}) rotate(-90)`} textAnchor="middle" fontSize="12" fill="var(--muted-foreground)">{yLabel}</text> : null}
      {series.map((item) => (
        <g key={item.key}>
          {segments(item.values).map((segment, index) => {
            const line = segment.map(([i, value]) => `${x(i).toFixed(1)},${y(value).toFixed(1)}`).join(' ');
            return (
              <g key={index}>
                {fill && segment.length > 1 ? <polygon points={`${x(segment[0][0])},${y(0)} ${line} ${x(segment[segment.length - 1][0])},${y(0)}`} fill={item.color} opacity="0.14" /> : null}
                {segment.length === 1 ? <circle cx={x(segment[0][0])} cy={y(segment[0][1])} r="2.5" fill={item.color} /> : <polyline points={line} fill="none" stroke={item.color} strokeWidth="1.8" strokeLinejoin="round" />}
              </g>
            );
          })}
        </g>
      ))}
    </svg>
    {/* Số liệu của biểu đồ cho trình đọc màn hình (biểu đồ vẽ không có giá trị đọc được); ẩn khỏi mắt thường. */}
    {/* Bọc trong div: `table` không co nhỏ hơn nội dung nên không tự bị cắt bởi `sr-only`, sẽ làm dài vùng cuộn. */}
    <div className="sr-only"><table>
      <caption>{ariaLabel}</caption>
      <thead><tr><th scope="col" />{series.map((item) => <th key={item.key} scope="col">{item.label}</th>)}</tr></thead>
      <tbody>
        {xLabels.map((label, index) => (
          <tr key={`${label}-${index}`}>
            <th scope="row">{label}</th>
            {series.map((item) => <td key={item.key}>{item.values[index] === null || item.values[index] === undefined ? '—' : format(item.values[index] as number)}</td>)}
          </tr>
        ))}
      </tbody>
    </table></div>
    </div>
  );
}

export function Legend({ series, align = 'end' }: { series: ChartSeries[]; align?: 'start' | 'end' }) {
  return (
    <ul className={`flex flex-wrap gap-x-4 gap-y-1 text-xs text-[var(--muted-foreground)] ${align === 'end' ? 'justify-end' : 'justify-start'}`}>
      {series.map((item) => (
        <li key={item.key} className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full" style={{ background: item.color }} aria-hidden="true" />{item.label}</li>
      ))}
    </ul>
  );
}
