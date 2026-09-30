import { expect, test } from '@playwright/test';
import { loginAs, startConversation } from './support/workspace';

/**
 * Trả lời agent đang chờ (wait input) bằng ô chat, rồi mở hội thoại mới từ sidebar khi đang ở trong
 * một hội thoại. Dùng kịch bản MCP của `_sample_b` (cổng "có điều tra không?" trước khi giao việc).
 * Model scripted: tests/e2e/model-scripts/mcp-sample-b.json.
 */
test('trả lời agent bằng ô chat tiếp tục đúng run; "Hội thoại mới" mở hội thoại trống', async ({ page }) => {
  await loginAs(page, 'user-b-desk-head');
  await startConversation(page, 'Tra giúp ticket TCK-1001 (trả lời bằng ô chat).', 'triage-lead');

  // Run chờ requester (wait input): khung soạn đổi nhãn (Spec 030 B3); gõ câu trả lời thay vì bấm nút trả lời nhanh.
  await expect(page.getByRole('group', { name: 'Trả lời nhanh' })).toBeVisible();
  await page.getByRole('combobox', { name: 'Trả lời câu hỏi của agent' }).fill('có');
  await page.getByRole('button', { name: 'Trả lời agent' }).click();

  const conclusion = page.getByRole('article', { name: 'Tin nhắn từ Dẫn nhóm phân loại sự cố' })
    .filter({ hasText: 'Kết quả tra ticket qua MCP (E2E).' });
  await expect(conclusion).toBeVisible();

  // Đang trong hội thoại: nút "+" ở sidebar mở hội thoại mới và không bị kéo về hội thoại cũ.
  await page.getByRole('button', { name: 'Hội thoại mới', exact: true }).first().click();
  await expect(page).toHaveURL(/\/conversations\/new$/);
  await expect(page.getByRole('heading', { name: 'Chưa có hội thoại' })).toBeVisible();
  await page.waitForTimeout(1_500);
  await expect(page).toHaveURL(/\/conversations\/new$/);
  await expect(conclusion).toHaveCount(0);
});
