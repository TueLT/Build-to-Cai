import { expect, test } from '@playwright/test';

/** Mật khẩu bất kỳ đủ 6 ký tự; SPEC 008 không đối chiếu mật khẩu. */
const MAT_KHAU = 'abcdef';

test('gác trước workspace, giữ phiên qua reload và đăng xuất được', async ({ page }) => {
  await page.goto('/');

  // Context sạch nên chưa có phiên: dừng ở màn đăng nhập, workspace chưa mount.
  await expect(page.getByLabel('Tên đăng nhập')).toBeVisible();
  await expect(page.getByRole('status')).toHaveCount(0);

  await page.getByLabel('Tên đăng nhập').fill('user-van-hanh');
  await page.getByLabel('Mật khẩu', { exact: true }).fill(MAT_KHAU);
  await page.getByRole('button', { name: 'Đăng nhập', exact: true }).click();

  await expect(page.getByRole('status')).toContainText('API sẵn sàng');

  await page.reload();
  await expect(page.getByRole('status')).toContainText('API sẵn sàng');

  await page.getByRole('button', { name: 'Đăng xuất' }).click();
  await expect(page.getByLabel('Tên đăng nhập')).toBeVisible();
});

test('từ chối tên đăng nhập không thuộc danh tính demo', async ({ page }) => {
  await page.goto('/');

  await page.getByLabel('Tên đăng nhập').fill('khong-ton-tai');
  await page.getByLabel('Mật khẩu', { exact: true }).fill(MAT_KHAU);
  await page.getByRole('button', { name: 'Đăng nhập', exact: true }).click();

  await expect(page.getByRole('alert')).toContainText('Tên đăng nhập hoặc mật khẩu không đúng');
  await expect(page.getByRole('status')).toHaveCount(0);
});
