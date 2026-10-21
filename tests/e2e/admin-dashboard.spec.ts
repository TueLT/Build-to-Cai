import { expect, test } from '@playwright/test';
import { apiAs, loginAs, switchPersona } from './support/workspace';

/**
 * Spec 013 (dashboard quản trị chỉ đọc, `_sample_b`): admin của org đăng nhập → Tổng quan → mục "Quản trị" hiện
 * (GET /admin/overview trả 200) → Kết nối: fixture MCP server (tools/mcp_fixture) truy cập
 * được, tool `ticket_lookup` khớp manifest đã pin → Audit: tìm `admin.view`. Người thường không thấy mục
 * này và API trả 403. Không có CAI_TRACE_URL_TEMPLATE trong E2E nên không có link trace.
 */
test('admin org: tổng quan → kết nối MCP → audit; người thường không thấy Quản trị', async ({ page }) => {
  await loginAs(page, 'user-b-admin');
  // Admin vào thẳng Tổng quan: lượt chạy theo trạng thái hiện tại, sự kiện trong 24 giờ, tracing tắt.
  await expect(page).toHaveURL(/\/overview$/);
  const overview = page.getByRole('region', { name: 'Tổng quan', exact: true });
  await expect(overview.getByRole('region', { name: 'Lượt chạy đang diễn ra', exact: true })).toContainText('Hiện tại');
  await expect(overview.getByRole('region', { name: 'Lỗi khi gọi tool', exact: true })).toContainText('24 giờ gần nhất');
  await expect(overview.getByText('Tắt (không gửi dữ liệu ra ngoài)')).toBeVisible();
  await expect(overview.getByText('Chưa cấu hình')).toBeVisible();

  const adminNav = page.getByRole('button', { name: 'Quản trị', exact: true });
  await expect(adminNav).toBeVisible();
  await adminNav.click();
  await expect(page).toHaveURL(/\/admin$/);

  // Kết nối: kiểm tra khi mở tab qua egress guard; tool khớp manifest đã pin lúc seed.
  await page.getByRole('tab', { name: 'Kết nối (MCP)' }).click();
  const servers = page.getByRole('table', { name: 'MCP server' });
  const bound = servers.getByRole('row').filter({ hasText: 'env:MCP_SERVICEDESK_URL' });
  await expect(bound).toContainText('Truy cập được');
  await expect(bound).toContainText('Có');
  const tool = page.getByRole('table', { name: 'Tool MCP' }).getByRole('row').filter({ hasText: 'ticket_lookup' });
  await expect(tool).toContainText('Khớp manifest');
  await expect(tool).toContainText('lookup_ticket');
  await expect(tool).toContainText('kb-researcher');

  // Audit: các lần xem dashboard ở trên đã ghi authorization:admin.view (cho phép), người thực hiện là admin.
  await page.getByRole('tab', { name: 'Audit' }).click();
  await page.getByLabel('Action').fill('admin.view');
  await page.getByRole('button', { name: 'Tìm', exact: true }).click();
  const audit = page.getByRole('table', { name: 'Audit' });
  const view = audit.getByRole('row').filter({ hasText: 'authorization:admin.view' }).first();
  await expect(view).toContainText('Cho phép');
  await expect(view).toContainText('Quản trị org mẫu B');

  // Lượt chạy: không cấu hình CAI_TRACE_URL_TEMPLATE nên không có link "Mở trace".
  await page.getByRole('tab', { name: 'Lượt chạy & hàng đợi' }).click();
  await expect(page.getByRole('table', { name: 'Lượt chạy' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Mở trace' })).toHaveCount(0);

  // Người thường của cùng org: API 403, sidebar không có mục Quản trị.
  const deskHead = await apiAs('user-b-desk-head');
  expect((await deskHead.get('admin/overview')).status()).toBe(403);
  await switchPersona(page, 'user-b-desk-head', 'Quản lý bàn dịch vụ chính');
  await expect(page.getByRole('button', { name: 'Trang chính', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Quản trị', exact: true })).toHaveCount(0);
});
