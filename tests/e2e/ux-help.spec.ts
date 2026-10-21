import { expect, test } from '@playwright/test';
import { accountButton, signIn, signOut } from './support/ux';

/**
 * Spec 140 §7, D12, D13 (check E6; north-star ER-2, ER-3): trang Trợ giúp mở từ menu tài khoản, có bài hướng dẫn, link
 * trang trạng thái khi deployment cấu hình (`CAI_STATUS_PAGE_URL` của backend E2E), chép được thông tin phiên bản; góp ý
 * gửi từ menu tài khoản tới được tab Góp ý của quản trị viên. Nội dung góp ý có mã ngẫu nhiên để không trùng lần chạy khác.
 */
const MANAGER = 'user-sample-manager';

test('Trợ giúp: bài hướng dẫn, trang trạng thái, chép thông tin phiên bản @goal:E6 @ns:ER-2 @ns:ER-3', async ({ page, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  await signIn(page, MANAGER);
  await accountButton(page).click();
  await page.getByRole('menuitem', { name: 'Trợ giúp' }).click();
  await expect(page).toHaveURL(/\/help$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Trợ giúp' })).toBeVisible();

  await page.getByText('Duyệt trước khi agent hành động').click();
  await expect(page.getByText(/thẻ "Yêu cầu duyệt"/)).toBeVisible();

  const status = page.getByRole('link', { name: /Trạng thái hệ thống/ });
  await expect(status).toHaveAttribute('href', 'https://status.example.com');
  await expect(status).toHaveAttribute('target', '_blank');

  await page.getByRole('button', { name: 'Chép thông tin' }).click();
  await expect(page.getByText('Đã chép thông tin phiên bản.', { exact: false })).toBeVisible();
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  expect(copied).toMatch(/^cAI web: \S+ \(built /);
  expect(copied).toContain('Page: /help');
  expect(copied).toContain(`(${MANAGER})`);

  // Bảng lệnh cũng mở được Trợ giúp.
  await page.goto('/workspace');
  await expect(accountButton(page)).toBeVisible();
  await page.keyboard.press('Control+K');
  await page.getByRole('dialog', { name: 'Tìm kiếm và lệnh' }).getByRole('combobox').fill('tro giup');
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/\/help$/);
});

test('góp ý từ menu tài khoản tới tab Góp ý của quản trị viên @goal:E6', async ({ page }) => {
  const code = `GY${Date.now().toString(36).toUpperCase()}`;
  await signIn(page, MANAGER);
  await page.goto('/tasks');
  await accountButton(page).click();
  await page.getByRole('menuitem', { name: 'Gửi góp ý' }).click();
  const dialog = page.getByRole('dialog', { name: 'Gửi góp ý' });
  await expect(dialog).toBeVisible();
  await dialog.getByText('Báo lỗi', { exact: true }).click();
  await expect(dialog.getByRole('radio', { name: 'Báo lỗi' })).toBeChecked();
  await expect(dialog.getByRole('button', { name: 'Gửi góp ý' })).toBeDisabled();
  await dialog.getByRole('textbox', { name: 'Nội dung' }).fill(`Nút tải về ở trang Công việc không chạy ${code}`);
  await expect(dialog.getByText(/Gửi kèm trang \/tasks/)).toBeVisible();
  await dialog.getByRole('button', { name: 'Gửi góp ý' }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByText('Cảm ơn bạn, góp ý đã được gửi.')).toBeVisible();

  await signOut(page);
  await signIn(page, 'user-sample-admin');
  await page.goto('/admin');
  await page.getByRole('tab', { name: 'Góp ý' }).click();
  const row = page.getByRole('row', { name: new RegExp(code) });
  await expect(row).toBeVisible();
  await expect(row.getByText('Báo lỗi')).toBeVisible();
  await expect(row.getByText('/tasks')).toBeVisible();
});

test.describe('điện thoại', () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });

  test('Trợ giúp vừa màn hình điện thoại @goal:E6', async ({ page }) => {
    await signIn(page, MANAGER);
    await page.goto('/help');
    await expect(page.getByRole('heading', { level: 1, name: 'Trợ giúp' })).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(0);
    await page.getByRole('button', { name: /^Gửi góp ý/ }).tap();
    await expect(page.getByRole('dialog', { name: 'Gửi góp ý' })).toBeVisible();
  });
});
