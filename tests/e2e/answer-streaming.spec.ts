import { expect, test } from '@playwright/test';
import { loginAs, startConversation } from './support/workspace';

/**
 * Spec 021: câu trả lời cuối của run gốc hiện dần theo delta thật (SSE `message.delta`), có con trỏ đang
 * viết, rồi được thay bằng tin nhắn hoàn chỉnh. Model scripted phát từng từ cách nhau 250 ms
 * (tests/e2e/model-scripts/answer-streaming.json); backend E2E bật CAI_ANSWER_STREAMING qua .env.example.
 */
const ANSWER = 'Câu trả lời stream E2E: đơn xuất trễ kho-a được tổng hợp từ dữ liệu mẫu, không có bước nào cần duyệt thêm.';

test('câu trả lời hiện dần theo delta rồi thay bằng tin nhắn hoàn chỉnh', async ({ page }) => {
  await loginAs(page, 'user-sample-manager');
  await startConversation(page, 'Trả lời ngắn giúp tôi (STREAM-E2E).', 'sample-orchestrator');

  const streaming = page.getByRole('article', { name: /^Câu trả lời đang viết từ / });
  await expect(streaming).toBeVisible();
  await expect(streaming.getByTestId('answer-cursor')).toBeAttached();
  const partial = (await streaming.getByTestId('answer-draft').textContent()) ?? '';
  expect(partial.length).toBeGreaterThan(0);
  expect(partial.length).toBeLessThan(ANSWER.length);
  expect(ANSWER.startsWith(partial.trimEnd())).toBe(true);

  const final = page.getByRole('article', { name: 'Tin nhắn từ Điều phối rà soát kho' }).filter({ hasText: ANSWER });
  await expect(final).toBeVisible();
  await expect(streaming).toHaveCount(0);
});
