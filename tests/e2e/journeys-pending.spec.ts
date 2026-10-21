import { test } from '@playwright/test';

/**
 * Hành trình của plan production (21/10/2026) chưa có test trình duyệt. Bước sở hữu viết test thật trong spec của mình
 * (giữ tag `@goal:J<n>` trong tên test) rồi xóa dòng tương ứng ở đây. Scorecard (`npm run goal:check`) tính hành trình chỉ
 * còn `fixme` là "pending", có cả test pass lẫn `fixme` là "partial". J1, J3, J4, J7, J8 đã có test: signup-journey.spec.ts,
 * mcp-tool.spec.ts, mcp-write.spec.ts, template-bundles.spec.ts, computer.spec.ts. J2 có phần Google (connect-card.spec.ts); dòng J2 dưới
 * đây là phần Meta, TikTok còn lại.
 */
const PENDING: Array<[id: string, step: number, title: string]> = [
  ['J2', 6, 'Kết nối tài khoản Meta, TikTok và xem tình trạng kết nối (phần Google: connect-card.spec.ts)'],
  ['J5', 4, 'Xem usage so với trần và nhận thông báo rõ khi chạm trần'],
  ['J6', 3, 'Xuất dữ liệu org rồi xóa org'],
];

for (const [id, step, title] of PENDING) {
  test.fixme(`${id}: ${title} (bước ${step}) @goal:${id}`, async () => {});
}
