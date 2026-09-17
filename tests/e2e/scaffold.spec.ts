import { expect, test } from '@playwright/test';

test('React kết nối FastAPI thật qua Vite proxy', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  const response = page.waitForResponse((item) => item.url().endsWith('/api/health'));
  await page.goto('/');
  expect((await response).status()).toBe(200);
  await expect(page.getByRole('heading', { name: 'Kết nối nền tảng' })).toBeVisible();
  await expect(page.getByRole('status')).toHaveText('API sẵn sàng');
  expect(errors).toEqual([]);
});
