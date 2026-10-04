import { expect, test } from '@playwright/test';
import {
  approveFromConversation, loginAs, openNotifications, startConversation, submitApproval, switchPersona,
} from './support/workspace';

/**
 * Spec 011 §5 flow 1 (`_sample`): requester chat → activity hiện delegation → phiếu duyệt có ứng viên
 * → duyệt → người nhận thấy task + notification. Model scripted: tests/e2e/model-scripts/sample.json.
 */
test('chat → phê duyệt → task cho người nhận', async ({ page }) => {
  await loginAs(page, 'user-sample-manager');
  await startConversation(page, 'Phân tích đơn xuất trễ ở kho-a tuần này.', 'sample-orchestrator');

  // Delegation: orchestrator giao song song hai specialist; run gốc dừng chờ requester duyệt.
  const activity = page.getByRole('region', { name: 'Hoạt động của Điều phối rà soát kho' });
  await expect(activity).toContainText('Chờ bạn duyệt đề xuất · 2/2 xong');
  // Khối hoạt động và bảng tiến độ mặc định thu gọn/đóng: mở ra để xem run con.
  await activity.getByTestId('activity-summary').click();
  await expect(activity).toContainText('Phân tích số liệu kho');
  await expect(activity).toContainText('Đọc quy định kho');
  await page.getByRole('button', { name: 'Hiện bảng tiến độ' }).click();
  const steps = page.getByRole('complementary', { name: 'Tiến độ, đầu ra và ngữ cảnh' });
  await expect(steps).toContainText('Phân tích số liệu kho');

  const dialog = await approveFromConversation(page);
  await expect(dialog.getByTestId('approval-kind')).toHaveText('Effect của Template');
  await expect(dialog).toContainText('Rà soát đơn xuất trễ kho-a (E2E)');
  // Ứng viên platform giải từ role reviewer: chỉ người khả dụng, người được đề xuất đánh dấu.
  const candidates = dialog.getByRole('region', { name: 'Ứng viên người nhận' });
  await expect(candidates).toContainText('Chuyên viên rà soát 1');
  await expect(candidates).toContainText('Được đề xuất');
  await expect(candidates).not.toContainText('Chuyên viên rà soát 2');
  await submitApproval(dialog);
  // Review UX 04/10 (#12): phiếu duyệt đã hiện kết quả effect ("Đã chuyển việc", submitApproval); không còn tin lặp.

  // Người nhận: notification task.assigned và task trong "Giao cho tôi".
  await switchPersona(page, 'user-sample-reviewer-1', 'Chuyên viên rà soát 1');
  const notifications = await openNotifications(page);
  const assigned = notifications.getByRole('button', { name: /^Được giao việc: Rà soát đơn xuất trễ kho-a \(E2E\)/ });
  await expect(assigned).toBeVisible();
  await assigned.click();
  await expect(page).toHaveURL(/\/tasks$/);
  const inspector = page.getByRole('complementary', { name: /^Task task_/ });
  await expect(inspector.getByRole('heading', { name: 'Rà soát đơn xuất trễ kho-a (E2E)' })).toBeVisible();
  await expect(page.getByRole('row', { name: /Rà soát đơn xuất trễ kho-a \(E2E\)/ })).toContainText('Trưởng vận hành kho');
});
