/**
 * DỮ LIỆU MÔ PHỎNG cho widget biểu đồ.
 *
 * Contract hiện chưa có route analytics nào (xem contracts/openapi.json), nên các số liệu dưới đây
 * là số minh họa, KHÔNG phải số thật của hệ thống. Mọi nơi hiển thị phải gắn nhãn "Dữ liệu mô phỏng".
 */

export interface MonthlyDataPoint {
  month: string;
  sales: number;
  users: number;
  sessions: number;
  orders: number;
}

export interface MetricSummary {
  id: string;
  label: string;
  value: string;
  change: string;
  isPositive: boolean;
  subtext: string;
}

export const salesDynamicsData: Record<'2021' | '2022', MonthlyDataPoint[]> = {
  '2021': [
    { month: 'Jan', sales: 42000, users: 4800, sessions: 12400, orders: 480 },
    { month: 'Feb', sales: 46000, users: 5100, sessions: 13100, orders: 520 },
    { month: 'Mar', sales: 49000, users: 5400, sessions: 14200, orders: 580 },
    { month: 'Apr', sales: 53000, users: 5900, sessions: 15600, orders: 640 },
    { month: 'May', sales: 58000, users: 6300, sessions: 16800, orders: 710 },
    { month: 'Jun', sales: 62000, users: 6700, sessions: 17900, orders: 780 },
    { month: 'Jul', sales: 67000, users: 7100, sessions: 18900, orders: 840 },
    { month: 'Aug', sales: 71000, users: 7400, sessions: 19800, orders: 890 },
    { month: 'Sep', sales: 74000, users: 7700, sessions: 20500, orders: 930 },
    { month: 'Oct', sales: 79000, users: 8100, sessions: 21800, orders: 990 },
    { month: 'Nov', sales: 83000, users: 8400, sessions: 22600, orders: 1050 },
    { month: 'Dec', sales: 88000, users: 8900, sessions: 24100, orders: 1120 },
  ],
  '2022': [
    { month: 'Jan', sales: 89000, users: 8900, sessions: 24300, orders: 1130 },
    { month: 'Feb', sales: 92000, users: 9100, sessions: 24900, orders: 1160 },
    { month: 'Mar', sales: 96000, users: 9350, sessions: 25700, orders: 1190 },
    { month: 'Apr', sales: 101000, users: 9600, sessions: 26400, orders: 1220 },
    { month: 'May', sales: 107000, users: 9900, sessions: 27200, orders: 1260 },
    { month: 'Jun', sales: 112000, users: 10200, sessions: 28100, orders: 1300 },
    { month: 'Jul', sales: 118000, users: 10500, sessions: 29000, orders: 1340 },
    { month: 'Aug', sales: 128430, users: 10920, sessions: 30400, orders: 1420 },
    { month: 'Sep', sales: 125000, users: 10800, sessions: 30100, orders: 1390 },
    { month: 'Oct', sales: 132000, users: 11200, sessions: 31200, orders: 1450 },
    { month: 'Nov', sales: 138000, users: 11600, sessions: 32400, orders: 1510 },
    { month: 'Dec', sales: 145000, users: 12100, sessions: 33800, orders: 1580 },
  ],
};

export const keyMetricSummaries: MetricSummary[] = [
  {
    id: 'orders',
    label: 'Đơn hàng mới',
    value: '1,240',
    change: '+14.2%',
    isPositive: true,
    subtext: 'so với tháng trước',
  },
  {
    id: 'approved',
    label: 'Đã phê duyệt',
    value: '1,180',
    change: '+8.6%',
    isPositive: true,
    subtext: 'tỷ lệ duyệt 95.1%',
  },
  {
    id: 'revenue',
    label: 'Doanh thu tháng',
    value: '$128,430',
    change: '+18.5%',
    isPositive: true,
    subtext: 'mục tiêu $120k',
  },
  {
    id: 'users',
    label: 'Người dùng hoạt động',
    value: '10,920',
    change: '+12.4%',
    isPositive: true,
    subtext: '30,400 lượt phiên',
  },
];
