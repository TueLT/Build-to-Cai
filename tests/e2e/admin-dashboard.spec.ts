import { expect, test } from '@playwright/test';
import { apiAs, loginAs, switchPersona } from './support/workspace';

/**
 * Spec 013 (dashboard quản trị chỉ đọc, `_sample_b`): admin của org đăng nhập → mục "Quản trị" hiện
 * (GET /admin/overview trả 200) → Tổng quan → Kết nối: fixture MCP server (tools/mcp_fixture) truy cập
 * được, tool `ticket_lookup` khớp manifest đã pin → Audit: tìm `admin.view`. Người thường không thấy mục
 * này và API trả 403. Không có CAI_TRACE_URL_TEMPLATE trong E2E nên không có link trace.
 */
test('admin org: tổng quan → kết nối MCP → audit; người thường không thấy Quản trị', async ({ page }) => {
  await loginAs(page, 'user-b-admin');
  const adminNav = page.getByRole('button', { name: 'Quản trị', exact: true });
  await expect(adminNav).toBeVisible();
  await adminNav.click();
  await expect(page).toHaveURL(/\/admin$/);

  // Tổng quan: đang chạy/chờ theo trạng thái hiện tại, sự kiện trong 24 giờ, tracing tắt.
  const current = page.getByRole('region', { name: 'Hiện tại', exact: true });
  await expect(current.getByRole('region', { name: 'Run đang chạy', exact: true })).toBeVisible();
  const events = page.getByRole('region', { name: '24 giờ gần nhất', exact: true });
  await expect(events.getByRole('region', { name: 'Lỗi tool call', exact: true })).toBeVisible();
  await expect(page.getByText('Tắt (không gửi dữ liệu ra ngoài)')).toBeVisible();
  await expect(page.getByText('Chưa cấu hình')).toBeVisible();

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

  // Audit: các lần xem dashboard ở trên đã ghi authorization:admin.view (allow).
  await page.getByRole('tab', { name: 'Audit' }).click();
  await page.getByLabel('Action').fill('admin.view');
  await page.getByRole('button', { name: 'Tìm', exact: true }).click();
  const audit = page.getByRole('table', { name: 'Audit' });
  await expect(audit.getByRole('row').filter({ hasText: 'authorization:admin.view' }).first()).toContainText('allow');
  await expect(audit).toContainText('user-b-admin');

  // Runs: không cấu hình CAI_TRACE_URL_TEMPLATE nên không có link "Mở trace".
  await page.getByRole('tab', { name: 'Runs & hàng đợi' }).click();
  await expect(page.getByRole('table', { name: 'Run' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Mở trace' })).toHaveCount(0);

  // Người thường của cùng org: API 403, sidebar không có mục Quản trị.
  const deskHead = await apiAs('user-b-desk-head');
  expect((await deskHead.get('admin/overview')).status()).toBe(403);
  await switchPersona(page, 'user-b-desk-head', 'Quản lý bàn dịch vụ chính (mẫu B)');
  await expect(page.getByRole('button', { name: 'Không gian làm việc', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Quản trị', exact: true })).toHaveCount(0);
});
