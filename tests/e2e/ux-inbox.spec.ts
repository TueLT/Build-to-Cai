import { expect, test } from '@playwright/test';
import { accountButton, signIn } from './support/ux';

/**
 * Spec 140 §6 (D10; north-star AC-3, AC-4): giao việc ở Trang chính → agent (model scripted, tests/e2e/model-scripts)
 * dừng chờ chính người giao duyệt. Thanh bên báo hội thoại đang chờ bạn duyệt, mục "Cần bạn xử lý" có số; trang `/inbox`
 * có dòng đó ở nhóm "Cần duyệt" và mở thẳng phiếu duyệt. `g` rồi `i` đi tới hộp.
 */
// Tiêu đề hội thoại là đầu tin nhắn đầu (cắt ngắn): mã riêng của lần chạy đặt ở đầu để tìm đúng dòng.
const MARK = `HOP-${Date.now().toString(36)}`;
const OBJECTIVE = `${MARK} phân tích đơn xuất trễ ở kho-a tuần này`;

test('phiếu duyệt đang chờ: thanh bên báo cần bạn, hộp Cần bạn xử lý mở đúng phiếu', {
  tag: ['@goal:E1', '@ns:AC-3', '@ns:AC-4'],
}, async ({ page }) => {
  test.setTimeout(120_000);
  await signIn(page, 'user-sample-manager');
  const composer = page.getByRole('region', { name: 'Giao việc' });
  await composer.getByPlaceholder('Mô tả công việc cần giao').fill(OBJECTIVE);
  // Nút gửi chỉ bật khi danh bạ agent đã về (Spec 140 §12 PR 5b).
  await expect(composer.getByRole('button', { name: 'Giao việc' })).toBeEnabled();
  await composer.getByPlaceholder('Mô tả công việc cần giao').press('Enter');
  await expect(page).toHaveURL(/\/conversations\/(?!new)[^/]+$/);
  await expect(page.getByRole('button', { name: 'Mở yêu cầu duyệt' })).toBeVisible({ timeout: 60_000 });

  // Thanh bên: hội thoại đang xem ghi "Đang chờ bạn duyệt"; agent có chấm "cần bạn".
  const sidebar = page.locator('aside.sidebar');
  const row = sidebar.locator('.conversation.active');
  await expect(row.getByTestId('conversation-needs-you')).toHaveText('Đang chờ bạn duyệt');
  await expect(sidebar.getByRole('button', { name: /^Điều phối rà soát kho\s*, \d+ cuộc trò chuyện đang chờ bạn/ })).toBeVisible();

  const nav = page.getByRole('navigation', { name: 'Điều hướng chính' }).getByRole('button', { name: /^Cần bạn xử lý/ });
  await expect(nav).toHaveText(/Cần bạn xử lý\s*[1-9]\d*/);
  await nav.click();
  await expect(page).toHaveURL(/\/inbox$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Cần bạn xử lý' })).toBeVisible();
  const approve = page.getByRole('region', { name: /^Cần duyệt/ });
  const item = approve.getByRole('listitem').filter({ hasText: MARK });
  await expect(item).toHaveCount(1);
  await expect(item).toContainText('Điều phối rà soát kho đang chờ bạn duyệt đề xuất');
  await item.getByRole('button').click();
  const dialog = page.getByRole('dialog', { name: 'Yêu cầu duyệt' });
  await expect(dialog).toContainText('Rà soát đơn xuất trễ kho-a (E2E)');
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();

  // Tab "Đã xử lý" mở được; phím g rồi i quay về hộp từ trang khác.
  await page.getByRole('tab', { name: 'Đã xử lý' }).click();
  await expect(page.getByRole('tab', { name: 'Đã xử lý', selected: true })).toBeVisible();
  await page.goto('/tasks');
  await expect(accountButton(page)).toBeVisible();
  await page.keyboard.press('g');
  await page.keyboard.press('i');
  await expect(page).toHaveURL(/\/inbox$/);
});
