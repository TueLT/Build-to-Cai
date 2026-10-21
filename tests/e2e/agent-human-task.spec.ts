import { expect, test } from '@playwright/test';
import {
  apiAs, approveFromConversation, loginAs, openNotifications, startConversation, submitApproval, switchPersona,
} from './support/workspace';

/**
 * Spec 011 §5 flow 2 (`_sample_b`): triage-lead giao kỹ thuật viên →
 * kỹ thuật viên mở task, gửi kết quả → run tiếp tục tới effect → requester duyệt và thấy kết quả.
 * Model scripted: tests/e2e/model-scripts/sample-b.json.
 */
test('agent giao việc cho người → người gửi kết quả → run tới effect', async ({ page }) => {
  const summary = 'Máy in đổi IP sau khi khởi động lại (E2E)';
  await loginAs(page, 'user-b-desk-head');
  const conversationUrl = await startConversation(page, 'Máy in mạng tầng 3 mất kết nối lặp lại.', 'desk-orchestrator');

  // Chế độ duyệt mặc định "Tự động" bỏ qua cổng "có điều tra không?" (Spec 054 §1, Q3): agent giao việc ngay.

  // triage-lead (agent) giao kỹ thuật viên khả dụng (người) — hiện trong khối hoạt động.
  const activity = page.getByRole('region', { name: 'Hoạt động của Điều phối bàn dịch vụ' });
  // Việc giao cho người chưa xong luôn hiện; run con nằm trong khối thu gọn.
  await expect(activity.getByRole('button', { name: /Kỹ thuật viên 1/ })).toBeVisible();
  await activity.getByTestId('activity-summary').click();
  await expect(activity).toContainText('Dẫn nhóm phân loại sự cố');
  await expect(activity).toContainText('Việc giao cho người');
  await expect(activity.getByRole('button', { name: /Kỹ thuật viên 1/ })).toContainText('Kiểm tra máy in mạng tại chỗ (E2E)');

  // Kỹ thuật viên: notification task.assigned → mở task → gửi kết quả.
  await switchPersona(page, 'user-b-tech-1', 'Kỹ thuật viên 1');
  const notifications = await openNotifications(page);
  await notifications.getByRole('button', { name: /^Được giao việc: / }).first().click();
  const inspector = page.getByRole('complementary', { name: /^Task task_/ });
  await expect(inspector.getByRole('heading', { name: 'Kiểm tra máy in mạng tại chỗ (E2E)' })).toBeVisible();
  const form = inspector.getByRole('form', { name: 'Gửi kết quả' });
  await expect(form.getByRole('radio', { name: 'Đã xong' })).toBeChecked();
  await form.getByLabel('Tóm tắt kết quả').fill(summary);
  const taskId = ((await inspector.getAttribute('aria-label')) ?? '').replace(/^Task /, '');
  await form.getByRole('button', { name: 'Gửi kết quả' }).click();
  // Không bám thông báo "Đã gửi kết quả": Inspector đọc lại task (version mới) rất nhanh và thông báo
  // tạm thời có thể biến mất trước khi kịp kiểm. Kiểm trạng thái bền: kết quả đã ghi, task hoàn tất.
  await expect(inspector.getByRole('region', { name: 'Kết quả đã ghi' })).toContainText(summary);
  await expect(inspector.getByText('Hoàn tất', { exact: true })).toBeVisible();
  await expect(inspector.getByRole('form', { name: 'Gửi kết quả' })).toHaveCount(0);
  const techApi = await apiAs('user-b-tech-1');
  await expect.poll(async () => {
    const task = await (await techApi.get(`tasks/${taskId}`)).json();
    return { status: task.status, outcome: task.human_result?.outcome, summary: task.human_result?.summary };
  }).toEqual({ status: 'completed', outcome: 'done', summary });
  await techApi.dispose();

  // Requester: run tiếp tục tới effect request_follow_up, phiếu duyệt mang kết quả hiện trường.
  await switchPersona(page, 'user-b-desk-head', 'Quản lý bàn dịch vụ chính');
  await page.goto(conversationUrl);
  const dialog = await approveFromConversation(page);
  await expect(dialog.getByTestId('approval-kind')).toHaveText('Việc có tác động');
  // Effect `request_follow_up` hiện bằng nhãn đọc được ("Cần làm tiếp"), không lộ action id.
  await expect(dialog).toContainText('Cần làm tiếp');
  await expect(dialog).not.toContainText('request_follow_up');
  await expect(dialog).toContainText(`Kết quả hiện trường: done - ${summary}`);
  await expect(dialog.getByRole('region', { name: 'Ứng viên người nhận' })).toContainText('Trưởng nhóm vận hành');
  // Review UX 04/10 (#12): yêu cầu duyệt hiện kết quả effect ("Đã chuyển việc", submitApproval); không còn tin lặp.
  await submitApproval(dialog);

  // Người nhận effect (ops-lead) có task mới.
  await switchPersona(page, 'user-b-ops-lead', 'Trưởng nhóm vận hành');
  // Nút kèm số việc đang chờ mình ("Công việc 1") khi số đếm đã tải.
  await page.getByRole('navigation', { name: 'Điều hướng chính' }).getByRole('button', { name: /^Công việc( \d+)?$/ }).click();
  await expect(page.getByRole('row', { name: /Khắc phục máy in mạng \(E2E\)/ })).toBeVisible();
});
