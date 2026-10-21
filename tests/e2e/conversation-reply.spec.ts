import { expect, test } from '@playwright/test';
import { composer, loginAs, newConversation, setApprovalMode } from './support/workspace';

const REQUESTER = 'user-b-desk-head';

/**
 * Trả lời agent đang chờ (wait input) bằng ô chat, rồi mở hội thoại mới từ sidebar khi đang ở trong
 * một hội thoại. Dùng kịch bản MCP của `_sample_b` (cổng "có điều tra không?" trước khi giao việc). Cổng chỉ hiện ở chế
 * độ duyệt "Duyệt kế hoạch" (Spec 054 §1; mặc định `auto` bỏ qua), nên spec đổi chế độ bằng chip cạnh ô nhập và trả về
 * `auto` khi xong. Model scripted: tests/e2e/model-scripts/mcp-sample-b.json.
 */
test.afterEach(async () => {
  await setApprovalMode(REQUESTER, 'auto');
});

test('trả lời agent bằng ô chat tiếp tục đúng run; "Cuộc trò chuyện mới" mở hội thoại trống', async ({ page }) => {
  await loginAs(page, REQUESTER);
  await newConversation(page, 'triage-lead');
  // Chip đổi ngay trên màn hình rồi lưu theo tài khoản (khóa trong lúc lưu); request kế tiếp pin chế độ mới.
  const chip = page.getByTestId('approval-mode-chip');
  await expect(chip).toHaveText('Tự động');
  await chip.click();
  await expect(chip).toHaveText('Duyệt kế hoạch');
  await expect(chip).toBeEnabled();
  await composer(page).fill('Tra giúp ticket TCK-1001 (trả lời bằng ô chat).');
  await composer(page).press('Enter');
  await expect(page).toHaveURL(/\/conversations\/(?!new)[^/]+$/);

  // Run chờ requester (wait input): khung soạn đổi nhãn (Spec 030 B3); gõ câu trả lời thay vì bấm nút trả lời nhanh.
  await expect(page.getByRole('group', { name: 'Trả lời nhanh' })).toBeVisible();
  await page.getByRole('combobox', { name: 'Trả lời câu hỏi của agent' }).fill('có');
  await page.getByRole('button', { name: 'Trả lời agent' }).click();

  const conclusion = page.getByRole('article', { name: 'Tin nhắn từ Dẫn nhóm phân loại sự cố' })
    .filter({ hasText: 'Kết quả tra ticket qua MCP (E2E).' });
  await expect(conclusion).toBeVisible();

  // Đang trong hội thoại: "Cuộc trò chuyện mới" ở sidebar mở hội thoại trống và không bị kéo về hội thoại cũ.
  await newConversation(page, 'triage-lead');
  await expect(page).toHaveURL(/\/conversations\/new$/);
  await expect(page.getByText('Cứ hỏi thẳng — Dẫn nhóm phân loại sự cố đang nghe đây.')).toBeVisible();
  await page.waitForTimeout(1_500);
  await expect(page).toHaveURL(/\/conversations\/new$/);
  await expect(conclusion).toHaveCount(0);
});
