import { expect, test } from '@playwright/test';
import { signIn } from './support/ux';
import { toasts } from './support/workspace';

/**
 * Spec 140 §8d (north-star MO-2): web cài được như ứng dụng. Chromium tự kiểm điều kiện cài (CDP
 * `Page.getInstallabilityErrors`: manifest, icon, start_url, display); trang Trợ giúp có nút "Cài cAI" khi trình duyệt
 * cho gọi hộp cài. Hộp cài thật không mở trong trình duyệt test, nên sự kiện `beforeinstallprompt` được giả trong trang.
 */
const MANAGER = 'user-sample-manager';

test('cài cAI như ứng dụng: Chromium nhận là cài được, Trợ giúp có nút Cài cAI và cách cài tay @goal:E1 @ns:MO-2', async ({ page }) => {
  await signIn(page, MANAGER);
  await page.goto('/help');

  // Manifest và icon đúng như trình duyệt cần.
  const href = await page.locator('link[rel="manifest"]').getAttribute('href');
  const manifest = await (await page.request.get(href!)).json();
  expect(manifest).toMatchObject({ start_url: '/', scope: '/', display: 'standalone', short_name: 'cAI' });
  for (const icon of manifest.icons as { src: string; sizes: string; purpose: string }[]) {
    const response = await page.request.get(icon.src);
    expect(response.status(), icon.src).toBe(200);
    expect(response.headers()['content-type']).toContain('image/png');
  }
  expect(manifest.icons.map((icon: { sizes: string; purpose: string }) => `${icon.sizes} ${icon.purpose}`))
    .toEqual(['192x192 any', '512x512 any', '512x512 maskable']);
  const cdp = await page.context().newCDPSession(page);
  const { installabilityErrors } = await cdp.send('Page.getInstallabilityErrors');
  // `in-incognito`: hồ sơ trình duyệt tạm của Playwright, không phải lỗi của app.
  expect(installabilityErrors.map((error) => error.errorId).filter((id) => id !== 'in-incognito')).toEqual([]);

  // Trợ giúp: cách cài tay theo nền tảng; trình duyệt cho gọi hộp cài thì có nút "Cài cAI".
  const section = page.getByRole('region', { name: 'Cài cAI lên máy' });
  await expect(section.getByRole('listitem')).toHaveCount(3);
  await expect(section.getByRole('listitem').first()).toContainText('Máy tính');
  await expect(section.getByRole('button', { name: 'Cài cAI' })).toHaveCount(0);
  await page.evaluate(() => {
    const event = new Event('beforeinstallprompt') as Event & { prompt: () => Promise<void>; userChoice: Promise<unknown> };
    event.prompt = async () => { (window as unknown as { __prompted: number }).__prompted = 1; };
    event.userChoice = Promise.resolve({ outcome: 'accepted' });
    window.dispatchEvent(event);
  });
  await section.getByRole('button', { name: 'Cài cAI' }).click();
  expect(await page.evaluate(() => (window as unknown as { __prompted?: number }).__prompted)).toBe(1);
  await expect(toasts(page).getByText('Đã cài cAI.')).toBeVisible();
  await expect(section.getByTestId('install-state')).toHaveText('cAI đang chạy như ứng dụng trên máy này.');
});
