import { test } from '@playwright/test';

/**
 * Hành trình của plan production (21/10/2026) chưa có test trình duyệt. Bước sở hữu viết test thật trong spec của mình
 * (giữ tag `@goal:J<n>` trong tên test) rồi xóa dòng tương ứng ở đây. Scorecard (`npm run goal:check`) tính hành trình chỉ
 * còn `fixme` là "pending", có cả test pass lẫn `fixme` là "partial". J1, J3, J4, J5, J7 đã có test: signup-journey.spec.ts,
 * mcp-tool.spec.ts, mcp-write.spec.ts, usage-cap.spec.ts, template-bundles.spec.ts. J2 có phần Google (connect-card.spec.ts,
 * connections-picker.spec.ts) và Meta (connections-meta.spec.ts); dòng J2 dưới đây là phần TikTok còn lại.
 */
const PENDING: Array<[id: string, step: number, title: string]> = [
  ['J2', 6, 'Kết nối tài khoản TikTok và xem tình trạng kết nối (phần Google: connect-card.spec.ts, connections-picker.spec.ts; Meta: connections-meta.spec.ts)'],
  ['J6', 3, 'Xuất dữ liệu org rồi xóa org'],
  ['J8', 5, 'Agent làm việc trong trình duyệt, người dùng xem, take over để đăng nhập, trả quyền và duyệt bước gửi cuối'],
];

for (const [id, step, title] of PENDING) {
  test.fixme(`${id}: ${title} (bước ${step}) @goal:${id}`, async () => {});
}
