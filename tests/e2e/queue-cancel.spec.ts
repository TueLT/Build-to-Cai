import { expect, test } from '@playwright/test';
import { approvalDialog, composer, loginAs, startConversation } from './support/workspace';

/**
 * Spec 062 (việc song song) + Spec 029 §2 + Spec 030 B1 (`_sample`): tin gửi khi yêu cầu trước đang chờ duyệt chạy
 * song song, tối đa 3 yêu cầu active mỗi người mỗi hội thoại (`CAI_MAX_ACTIVE_REQUESTS_PER_REQUESTER`, mặc định 3);
 * quá trần thì tin xếp hàng, dòng "Đang xếp hàng… đang chờ bạn duyệt" mở đúng yêu cầu duyệt; hủy một yêu cầu đang chờ
 * thì tin đang xếp hàng chạy. Model scripted: tests/e2e/model-scripts/sample.json (orchestrator giao việc rồi xin duyệt).
 */
const ACTIVITY = 'Hoạt động của Điều phối rà soát kho';

test('tin gửi khi đang chờ duyệt chạy song song tới trần; quá trần thì xếp hàng; hủy một yêu cầu thì tin sau chạy',
  async ({ page }) => {
    test.setTimeout(240_000);
    await loginAs(page, 'user-sample-manager');
    await startConversation(page, 'Phân tích đơn xuất trễ ở kho-a (hàng chờ E2E 1).', 'sample-orchestrator');
    const activities = page.getByRole('region', { name: ACTIVITY });
    await expect(activities.nth(0)).toContainText('Chờ bạn duyệt đề xuất', { timeout: 60_000 });

    // Chờ duyệt không biến tin mới thành câu trả lời: tin 2 và 3 chạy song song, mỗi tin tới yêu cầu duyệt của nó.
    for (const n of [2, 3]) {
      await composer(page).fill(`Phân tích đơn xuất trễ ở kho-a (hàng chờ E2E ${n}).`);
      await composer(page).press('Enter');
      await expect(activities.nth(n - 1)).toContainText('Chờ bạn duyệt đề xuất', { timeout: 60_000 });
    }
    const running = page.getByRole('region', { name: 'Việc đang chạy của bạn' });
    await expect(running.getByRole('button', { name: /^Việc #\d+: .* — Chờ duyệt$/ })).toHaveCount(3);

    // Tin thứ 4 vượt trần: xếp hàng sau yêu cầu trước; dòng trạng thái mở đúng yêu cầu duyệt đang chặn.
    await composer(page).fill('Câu hỏi tiếp theo khi đang chờ duyệt (hàng chờ E2E 4).');
    await composer(page).press('Enter');
    const queueLine = page.getByRole('status').filter({ hasText: /Đang xếp hàng.* sau yêu cầu trước — đang chờ bạn duyệt/ });
    await expect(queueLine).toBeVisible({ timeout: 60_000 });
    await queueLine.getByRole('button', { name: 'Mở yêu cầu duyệt đang chờ', exact: true }).click();
    const dialog = approvalDialog(page);
    await expect(dialog.getByTestId('approval-kind')).toBeVisible();
    await dialog.getByRole('button', { name: 'Đóng' }).first().click();
    await expect(dialog).toBeHidden();

    // Hủy yêu cầu đầu: yêu cầu đó dừng, tin đang xếp hàng chạy (tới yêu cầu duyệt của chính nó); hai yêu cầu kia vẫn chờ.
    await activities.nth(0).getByRole('button', { name: 'Hủy yêu cầu đang chờ', exact: true }).click();
    await page.getByRole('button', { name: 'Xác nhận hủy', exact: true }).click();
    await expect(activities.nth(0)).toContainText('Đã hủy');
    await expect(queueLine).toHaveCount(0);
    await expect(activities.nth(3)).toContainText('Chờ bạn duyệt đề xuất', { timeout: 60_000 });
    await expect(running.getByRole('button', { name: /^Việc #\d+: .* — Chờ duyệt$/ })).toHaveCount(3);
  });
