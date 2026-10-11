import { expect, test } from '@playwright/test';
import { loginAs, startConversation } from './support/workspace';

/**
 * Spec 025: dòng hoạt động của run. Model scripted (tests/e2e/model-scripts/run-activity.json) phát tóm tắt suy nghĩ
 * giả từng từ cách nhau 450 ms ở lượt đầu của điều phối, rồi giao việc cho chuyên viên phân tích (metrics_query) và trả
 * lời. Backend E2E để `CAI_REASONING_SUMMARY` mặc định (`auto` ở CAI_ENV=test). Dữ liệu tổng hợp của Template `_sample`.
 */
const THOUGHT = 'Tóm tắt suy nghĩ E2E: cần số liệu đơn xuất trễ kho-a trước, nên giao cho chuyên viên phân tích số liệu rồi mới tổng hợp câu trả lời.';
const ANSWER = 'Kết luận TIMELINE-E2E: đã tổng hợp số liệu đơn xuất trễ kho-a từ chuyên viên phân tích (dữ liệu tổng hợp).';

test('dòng hoạt động hiện từng bước khi đang chạy, mở được tóm tắt suy nghĩ, dựng lại sau khi tải lại', async ({ page }) => {
  await loginAs(page, 'user-sample-manager');
  await startConversation(page, 'Phân tích đơn xuất trễ kho-a giúp tôi (TIMELINE-E2E).', 'sample-orchestrator');

  // Dòng bước nằm trong khối hoạt động (mặc định thu gọn): mở khối để xem.
  await page.getByRole('region', { name: 'Hoạt động của Điều phối rà soát kho' }).getByTestId('activity-summary').click();
  const timeline = page.getByRole('region', { name: 'Tiến trình của Điều phối rà soát kho' });
  const summary = timeline.getByTestId('timeline-summary');
  // Đang chạy: một dòng thu gọn với agent, việc đang làm, thời gian, budget cây.
  await expect(summary).toContainText('Điều phối rà soát kho · đang suy nghĩ…');
  await expect(summary).toContainText(/\d\d:\d\d · 1\/48 bước/);

  await summary.click();
  const thinking = timeline.getByRole('button', { name: /^Đang suy nghĩ…/ });
  await thinking.click();
  const reasoning = timeline.getByTestId('reasoning-summary');
  await expect(reasoning).toContainText('Tóm tắt suy nghĩ E2E');
  const partial = (await reasoning.textContent()) ?? '';
  // Phần tạm là tiền tố của bản đầy đủ (đang stream hoặc vừa đủ); bản đã lưu kiểm ở dưới sau khi tải lại.
  expect(THOUGHT.startsWith(partial.trim())).toBe(true);
  await expect(timeline.getByText('Tóm tắt suy nghĩ của agent, có thể không khớp hoàn toàn hành động.')).toBeVisible();

  // Chạy tiếp: giao việc, tool của agent con, rồi câu trả lời; bước đầu giữ bản đã lưu đầy đủ.
  const answer = page.getByRole('article', { name: 'Tin nhắn từ Điều phối rà soát kho' }).filter({ hasText: ANSWER });
  await expect(answer).toBeVisible({ timeout: 60_000 });
  const done = page.getByRole('region', { name: 'Tiến trình của Điều phối rà soát kho' });
  // Spec 040: hội thoại chính chỉ đếm bước của agent gốc; bước của agent con nằm trong trao đổi.
  await expect(done.getByTestId('timeline-summary')).toContainText(/Xem các bước · \d+ bước suy nghĩ/);

  await page.reload();
  await page.getByRole('region', { name: 'Hoạt động của Điều phối rà soát kho' }).getByTestId('activity-summary').click();
  const rebuilt = page.getByRole('region', { name: 'Tiến trình của Điều phối rà soát kho' });
  await rebuilt.getByTestId('timeline-summary').click();
  await expect(rebuilt.getByText('Giao việc cho Phân tích số liệu kho')).toBeVisible();
  await expect(rebuilt.getByTestId('timeline-tool')).toHaveCount(0);
  const first = rebuilt.getByRole('button', { name: /^Đã suy nghĩ/ }).first();
  await first.click();
  await expect(rebuilt.getByTestId('reasoning-summary').first()).toHaveText(THOUGHT);

  // Tool của agent con: mở trao đổi giữa agent → "Xem các bước của …".
  await rebuilt.getByTestId('timeline-thread-link').click();
  await page.getByRole('button', { name: 'Xem các bước của Phân tích số liệu kho' }).click();
  const child = page.getByRole('region', { name: 'Tiến trình của Phân tích số liệu kho' });
  await child.getByTestId('timeline-summary').click();
  const tool = child.getByTestId('timeline-tool');
  await expect(tool).toContainText('metrics_query');
  await expect(tool).toContainText('"metric_id":"don-xuat-tre"');
  await expect(tool.getByRole('img', { name: 'Xong' })).toBeVisible();
});
