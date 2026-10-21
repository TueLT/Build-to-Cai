import { test } from '@playwright/test';

/**
 * Hành trình của plan production (21/10/2026) chưa có test trình duyệt. Bước sở hữu viết test thật trong spec của mình
 * (giữ tag `@goal:J<n>` trong tên test) rồi xóa dòng tương ứng ở đây. Scorecard (`npm run goal:check`) tính hành trình chỉ
 * còn `fixme` là "pending". J1, J3, J4 đã có test: signup-journey.spec.ts, mcp-tool.spec.ts, mcp-write.spec.ts.
 */
const PENDING: Array<[id: string, step: number, title: string]> = [
  ['J2', 6, 'Kết nối tài khoản Google, Meta, TikTok và xem tình trạng kết nối'],
  ['J5', 4, 'Xem usage so với trần và nhận thông báo rõ khi chạm trần'],
  ['J6', 3, 'Xuất dữ liệu org rồi xóa org'],
  ['J7', 7, 'Admin xuất Template và nhập vào org khác'],
  ['J8', 5, 'Agent làm việc trong trình duyệt, người dùng xem, take over để đăng nhập, trả quyền và duyệt bước gửi cuối'],
];

for (const [id, step, title] of PENDING) {
  test.fixme(`${id}: ${title} (bước ${step}) @goal:${id}`, async () => {});
}
