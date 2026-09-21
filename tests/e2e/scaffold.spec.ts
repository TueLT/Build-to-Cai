import { expect, test } from '@playwright/test';

test('React kết nối FastAPI thật qua Vite proxy', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  // Test này kiểm FE nối BE thật, không kiểm màn đăng nhập. Seed phiên demo để qua gate
  // đăng nhập (SPEC 008); luồng đăng nhập có spec riêng ở login.spec.ts.
  await page.addInitScript(() => {
    window.localStorage.setItem('cai-session-user', 'user-van-hanh');
  });
  const response = page.waitForResponse((item) => item.url().endsWith('/api/health'));
  await page.goto('/');
  expect((await response).status()).toBe(200);
  // Trạng thái health nằm ở topbar của workspace; neo theo role/aria, không theo nhãn hiển thị.
  await expect(page.getByRole('status')).toContainText('API sẵn sàng');
  expect(errors).toEqual([]);
});
