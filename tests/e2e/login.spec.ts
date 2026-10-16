import { expect, test } from '@playwright/test';
import { loginAs, openAgentProfile, personaButton, sidebarAgent, switchPersona } from './support/workspace';

/** Mật khẩu bất kỳ đủ 6 ký tự; màn đăng nhập mô phỏng không đối chiếu mật khẩu (Spec 011 §3). */
const MAT_KHAU = 'abcdef';

test('đăng nhập bằng người mẫu, gửi X-Dev-User, giữ phiên qua reload và đăng xuất', async ({ page, context }) => {
  await page.goto('/');
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByLabel('Tên đăng nhập')).toBeVisible();
  // Nút Google giả đã bỏ (Spec 011 §3).
  await expect(page.getByRole('button', { name: /Google/ })).toHaveCount(0);

  await page.getByLabel('Tên đăng nhập').fill('user-sample-manager');
  await page.getByLabel('Mật khẩu', { exact: true }).fill(MAT_KHAU);
  const taskRequest = page.waitForRequest((item) => item.url().includes('/api/v1/tasks'));
  await page.getByRole('button', { name: 'Đăng nhập', exact: true }).click();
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
  await expect(page.getByLabel('Tên đăng nhập')).toBeVisible();
  expect(await page.evaluate(() => sessionStorage.getItem('cai-session-user'))).toBeNull();
});

test('từ chối tên đăng nhập không có trong people file', async ({ page }) => {
  await page.goto('/');
  await page.getByLabel('Tên đăng nhập').fill('user-khong-ton-tai');
  await page.getByLabel('Mật khẩu', { exact: true }).fill(MAT_KHAU);
  await page.getByRole('button', { name: 'Đăng nhập', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('Tên đăng nhập hoặc mật khẩu không đúng');
  await expect(personaButton(page)).toHaveCount(0);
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

  // Không có agent.execute: gửi yêu cầu cho agent bị API từ chối và lỗi hiển thị trong chat.
  await page.getByRole('button', { name: 'Hội thoại mới', exact: true }).first().click();
  const composer = page.getByRole('combobox', { name: 'Nhập yêu cầu gửi cho agent…' });
  await composer.fill('Thử gửi khi không có role');
  await composer.press('Enter');
  await expect(page.getByRole('alert').filter({ hasText: 'HTTP 403' }).first()).toBeVisible();
});
