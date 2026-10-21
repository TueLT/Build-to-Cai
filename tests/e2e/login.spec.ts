import { expect, test } from '@playwright/test';
import { apiAs, loginAs, openAgentProfile, personaButton, sidebarAgent, switchPersona } from './support/workspace';

test('đăng nhập bằng người mẫu, gửi X-Dev-User, giữ phiên qua reload và đăng xuất', async ({ page, context }) => {
  await page.goto('/');
  await expect(page).toHaveURL(/\/login$/);
  // Chỉ còn bộ chọn người mẫu (và nút Google khi bật): không có ô tên đăng nhập/mật khẩu (20/10/2026).
  await expect(page.getByRole('button', { name: 'Chọn người dùng mẫu' })).toBeVisible();
  await expect(page.getByRole('textbox')).toHaveCount(0);
  // Nút Google giả đã bỏ (Spec 011 §3).
  await expect(page.getByRole('button', { name: /Google/ })).toHaveCount(0);

  await page.getByRole('button', { name: 'Chọn người dùng mẫu' }).click();
  await page.locator('[role="option"][data-value="user-sample-manager"]').click();
  const taskRequest = page.waitForRequest((item) => item.url().includes('/api/v1/tasks'));
  await page.getByRole('button', { name: 'Vào bằng người mẫu' }).click();
  expect((await taskRequest).headers()['x-dev-user']).toBe('user-sample-manager');
  await expect(page).toHaveURL(/\/workspace$/);
  await expect(personaButton(page)).toContainText('Trưởng vận hành kho');
  // Agent đích lấy từ API (Template _sample), không hardcode.
  await expect(sidebarAgent(page, 'sample-orchestrator')).toBeVisible();

  await page.reload();
  await expect(personaButton(page)).toContainText('Trưởng vận hành kho');
  expect(await page.evaluate(() => sessionStorage.getItem('cai-session-user'))).toBe('user-sample-manager');

  // Phiên chỉ sống trong tab: tab mới (hay mở lại trình duyệt) phải đăng nhập lại.
  const otherTab = await context.newPage();
  await otherTab.goto('/');
  await expect(otherTab).toHaveURL(/\/login$/);
  await otherTab.close();

  // Đăng xuất nằm trong menu tài khoản ở chân sidebar.
  await page.getByRole('button', { name: /^Tài khoản:/ }).click();
  await page.getByRole('menuitem', { name: 'Đăng xuất' }).click();
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole('button', { name: 'Chọn người dùng mẫu' })).toBeVisible();
  expect(await page.evaluate(() => sessionStorage.getItem('cai-session-user'))).toBeNull();
});

test('chuyển persona sang người của org khác: header và danh bạ đổi theo', async ({ page }) => {
  await loginAs(page, 'user-sample-manager');
  await expect(sidebarAgent(page, 'sample-orchestrator')).toBeVisible();

  const nextTasks = page.waitForRequest((item) =>
    item.url().includes('/api/v1/tasks') && item.headers()['x-dev-user'] === 'user-b-desk-head');
  await switchPersona(page, 'user-b-desk-head', 'Quản lý bàn dịch vụ chính');
  await nextTasks;
  expect(await page.evaluate(() => sessionStorage.getItem('cai-session-user'))).toBe('user-b-desk-head');
  // Agent của org-sample-b thay cho agent của org-sample.
  await expect(sidebarAgent(page, 'desk-orchestrator')).toBeVisible();
  await expect(sidebarAgent(page, 'sample-orchestrator')).toHaveCount(0);
});

test('người không có role thấy UI bị giới hạn theo phản hồi API', async ({ page }) => {
  await loginAs(page, 'user-sample-no-role');
  await expect(personaButton(page)).toContainText('Tài khoản kiểm thử không có role');

  // Agent là trường danh bạ (200), cấu hình agent cần agent.read → hồ sơ agent không có tab Cấu hình.
  const profile = await openAgentProfile(page, 'Điều phối rà soát kho');
  await expect(page).toHaveURL(/\/members$/);
  await expect(profile.getByRole('tab', { name: 'Tổng quan', exact: true })).toBeVisible();
  await expect(profile.getByRole('tab', { name: 'Cấu hình', exact: true })).toHaveCount(0);
  await expect(page.getByRole('form', { name: 'Sửa cấu hình agent' })).toHaveCount(0);

  // Không có agent.execute: sidebar không có agent để mở hội thoại, trang chính nói rõ lý do; API vẫn từ chối gửi thẳng.
  await page.getByRole('button', { name: 'Trang chính', exact: true }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Bạn chưa được cấp quyền dùng agent nào' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Agent & cuộc trò chuyện' }).locator('[data-agent-id]')).toHaveCount(0);
  const api = await apiAs('user-sample-no-role');
  const refused = await api.post('conversations', {
    headers: { 'Idempotency-Key': `e2e-no-role-${Date.now()}` }, data: { target_agent_id: 'sample-orchestrator' },
  });
  expect(refused.status()).toBe(403);
  await api.dispose();
});
