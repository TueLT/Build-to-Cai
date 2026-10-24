import { expect, test, type Page } from '@playwright/test';
import { accountButton, signIn } from './support/ux';
import { apiAs } from './support/workspace';

/**
 * Spec 140 §4 (north-star ST-1): Cài đặt là trung tâm tài khoản. Người dùng thường chỉ thấy nhóm Cá nhân, admin thêm nhóm Tổ
 * chức; ngôn ngữ đổi ngay và lưu ở tài khoản nên máy khác mở đúng ngôn ngữ; điện thoại là danh sách mục, vào mục có nút quay
 * lại.
 */
const MANAGER = 'user-sample-manager';
const PERSONAL = ['Hồ sơ', 'Tùy chọn', 'Thông báo', 'Kết nối', 'Chế độ duyệt', 'Giao diện chat'];

test.afterEach(async () => {
  // DB E2E dùng chung: người mẫu về lại tiếng Việt.
  const api = await apiAs(MANAGER);
  const prefs = await (await api.get('me/preferences')).json();
  if (prefs.locale && prefs.locale !== 'vi') {
    await api.put('me/preferences', { data: { expected_version: prefs.version, locale: 'vi' },
      headers: { 'Idempotency-Key': crypto.randomUUID() } });
  }
  await api.dispose();
});

function group(page: Page, name: string, nav = 'Mục cài đặt') {
  return page.getByRole('navigation', { name: nav }).getByRole('group', { name });
}

test('Cài đặt: mục cá nhân cho mọi người, mục tổ chức chỉ cho admin, ngôn ngữ theo tài khoản sang máy khác @goal:E1 @ns:ST-1',
  async ({ page, browser }) => {
    await signIn(page, MANAGER);
    await accountButton(page).click();
    await page.getByRole('menuitem', { name: 'Cài đặt' }).click();
    await expect(page).toHaveURL(/\/settings\/profile$/);
    const personal = group(page, 'Cá nhân');
    for (const name of PERSONAL) await expect(personal.getByRole('link', { name })).toBeVisible();
    await expect(group(page, 'Tổ chức')).toHaveCount(0);
    const profile = page.getByRole('region', { name: 'Hồ sơ' });
    await expect(profile).toContainText('Người dùng mẫu (môi trường thử)');
    await expect(page.getByRole('region', { name: 'Đăng xuất' }).getByRole('button', { name: 'Đăng xuất' })).toBeVisible();

    // Ngôn ngữ: đổi ngay trên máy này và lưu ở tài khoản.
    await personal.getByRole('link', { name: 'Tùy chọn' }).click();
    await page.getByRole('radiogroup', { name: 'Ngôn ngữ' }).getByText('English').click();
    await expect(page.getByRole('radiogroup', { name: 'Language' })).toBeVisible();
    await expect(group(page, 'Personal', 'Settings sections').getByRole('link', { name: 'Profile' })).toBeVisible();
    await expect.poll(async () => {
      const api = await apiAs(MANAGER);
      const value = (await (await api.get('me/preferences')).json()).locale;
      await api.dispose();
      return value;
    }).toBe('en');

    // Máy khác (trình duyệt mới, mặc định tiếng Việt): sau khi đăng nhập, app theo ngôn ngữ đã lưu.
    const other = await browser.newContext();
    const second = await other.newPage();
    await signIn(second, MANAGER);
    await second.goto('/settings/preferences');
    await expect(second.getByRole('radiogroup', { name: 'Language' }).getByRole('radio', { name: 'English' })).toBeChecked();
    await other.close();

    // Admin có thêm nhóm Tổ chức.
    const adminContext = await browser.newContext();
    const admin = await adminContext.newPage();
    await signIn(admin, 'user-sample-admin');
    await admin.goto('/settings');
    const org = group(admin, 'Tổ chức');
    for (const name of ['Model', 'Nhà cung cấp model', 'Sử dụng', 'Dữ liệu']) {
      await expect(org.getByRole('link', { name, exact: true })).toBeVisible();
    }
    await adminContext.close();
  });

test.describe('điện thoại', () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test('Cài đặt trên điện thoại: danh sách mục, vào mục rồi quay lại @goal:E1 @ns:ST-1', async ({ page }) => {
    await signIn(page, MANAGER);
    await page.goto('/settings');
    await expect(page.getByRole('heading', { level: 1, name: 'Cài đặt' })).toBeVisible();
    await group(page, 'Cá nhân').getByRole('link', { name: 'Thông báo' }).click();
    await expect(page).toHaveURL(/\/settings\/notifications$/);
    await expect(page.getByRole('navigation', { name: 'Mục cài đặt' })).toHaveCount(0);
    await page.getByRole('link', { name: 'Cài đặt', exact: true }).click();
    await expect(page).toHaveURL(/\/settings\/?$/);
    await expect(group(page, 'Cá nhân').getByRole('link', { name: 'Hồ sơ' })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
  });
});
