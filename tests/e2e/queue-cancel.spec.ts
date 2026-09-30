import { expect, test } from '@playwright/test';
import { composer, loginAs, startConversation } from './support/workspace';

/**
 * Spec 029 §2 + Spec 030 B1 (`_sample`): tin gửi khi yêu cầu trước đang chờ duyệt hiện "đang xếp hàng… đang chờ bạn
 * duyệt" kèm link mở đúng phiếu; requester hủy yêu cầu đang chờ thì tin đang xếp hàng chạy tiếp.
 * Model scripted: tests/e2e/model-scripts/sample.json (orchestrator giao việc rồi xin duyệt).
 */
test('tin đang xếp hàng sau phiếu duyệt; hủy yêu cầu đang chờ thì tin sau chạy', async ({ page }) => {
  await loginAs(page, 'user-sample-manager');
  await startConversation(page, 'Phân tích đơn xuất trễ ở kho-a (hàng chờ E2E).', 'sample-orchestrator');
  const firstActivity = page.getByRole('region', { name: 'Hoạt động của Điều phối rà soát kho' }).first();
  await expect(firstActivity).toContainText('Chờ bạn duyệt đề xuất');

  // Chờ duyệt không biến tin mới thành câu trả lời: tin gửi đi xếp hàng sau yêu cầu trước.
  await composer(page).fill('Câu hỏi tiếp theo khi đang chờ duyệt (hàng chờ E2E).');
  await composer(page).press('Enter');
  const queueLine = page.getByRole('status').filter({ hasText: 'Đang xếp hàng sau yêu cầu trước — đang chờ bạn duyệt' });
  await expect(queueLine).toBeVisible();
  await queueLine.getByRole('button', { name: 'Mở phiếu duyệt đang chờ', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'Phiếu duyệt' });
  await expect(dialog.getByTestId('approval-kind')).toBeVisible();
  await dialog.getByRole('button', { name: 'Đóng' }).first().click();
  await expect(dialog).toBeHidden();

  // Hủy yêu cầu đang chờ: yêu cầu trước dừng, tin đang xếp hàng chạy (tới phiếu duyệt của chính nó).
  await page.getByRole('button', { name: 'Hủy yêu cầu đang chờ', exact: true }).click();
  await page.getByRole('button', { name: 'Xác nhận hủy', exact: true }).click();
  await expect(page.getByRole('region', { name: 'Hoạt động của Điều phối rà soát kho' }).first()).toContainText('Đã hủy');
  await expect(queueLine).toHaveCount(0);
  await expect(page.getByRole('region', { name: 'Hoạt động của Điều phối rà soát kho' }).nth(1))
    .toContainText('Chờ bạn duyệt đề xuất');
});
