import { expect, test } from '@playwright/test';
import { signIn } from './support/ux';

/**
 * Spec 140 §2 (D11, ER-1): URL lạ có trang "Không tìm thấy", trang của quản trị viên có trang "chưa có quyền" thay banner đỏ
 * thô, lỗi API có mã yêu cầu chép được, mất mạng có dải báo. Backend scripted, Template fixture `_sample`.
 */
test('404, chưa có quyền và mã yêu cầu chép được', { tag: ['@goal:E1', '@ns:ER-1'] }, async ({ page, context }) => {
  await signIn(page, 'user-sample-manager');

  await page.goto('/khong-co-trang-nay');
  await expect(page.getByRole('heading', { name: 'Không tìm thấy trang này' })).toBeVisible();
  await page.getByRole('link', { name: 'Về Trang chính' }).click();
  await expect(page).toHaveURL(/\/workspace$/);

  for (const path of ['/admin', '/overview', '/template', '/tickets']) {
    await page.goto(path);
    await expect(page.getByRole('heading', { name: 'Bạn chưa có quyền xem trang này' })).toBeVisible();
    await expect(page.getByText('Không đủ quyền')).toHaveCount(0);
  }

  // Lỗi máy chủ trên trang Công việc: câu dễ hiểu, nút chép mã yêu cầu.
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  await page.route('**/api/v1/tasks**', (route) => route.fulfill({
    status: 500, contentType: 'application/json',
    body: JSON.stringify({ code: 'internal_error', message: 'boom', correlation_id: 'req-e2e-140', retryable: true }),
  }));
  await page.goto('/tasks');
  const alert = page.getByRole('alert').filter({ hasText: 'cAI gặp lỗi khi xử lý việc này' }).first();
  await expect(alert).toBeVisible();
  await alert.getByRole('button', { name: 'Sao chép mã yêu cầu' }).click();
  await expect(alert.getByText('Đã sao chép')).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe('req-e2e-140');
});

test('mất mạng có dải báo, có mạng lại thì ẩn', { tag: ['@goal:E1', '@ns:ER-1'] }, async ({ page, context }) => {
  await signIn(page, 'user-sample-manager');
  await context.setOffline(true);
  const banner = page.getByRole('status').filter({ hasText: 'Mất kết nối mạng' });
  await expect(banner).toBeVisible();
  await context.setOffline(false);
  await expect(banner).toBeHidden();
});

test('Trang chính: danh bạ agent chưa về thì chưa giao việc được, về rồi thì gửi được', { tag: ['@goal:E1', '@ns:ER-1'] }, async ({ page }) => {
  // Giữ GET /agents cho tới khi test thả ra, như mạng chậm lúc mở trang.
  let release: () => void = () => {};
  const held = new Promise<void>((resolve) => { release = resolve; });
  await page.route(/\/api\/v1\/agents(\?.*)?$/, async (route) => {
    await held;
    await route.continue();
  });
  await signIn(page, 'user-sample-manager');
  const composer = page.getByRole('region', { name: 'Giao việc' });
  await composer.getByPlaceholder('Mô tả công việc cần giao').fill('Rà soát tồn kho A');
  await expect(composer.getByRole('status')).toHaveText('Đang tải danh sách agent…');
  await expect(composer.getByRole('button', { name: 'Giao việc' })).toBeDisabled();
  await composer.getByPlaceholder('Mô tả công việc cần giao').press('Enter');
  await expect(page).toHaveURL(/\/workspace$/);
  await expect(page.getByText('Thông tin gửi lên chưa hợp lệ')).toHaveCount(0);

  release();
  await expect(composer.getByRole('status')).toHaveCount(0);
  await expect(composer.getByRole('button', { name: 'Giao việc' })).toBeEnabled();
});
