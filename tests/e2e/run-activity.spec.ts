import { expect, test } from '@playwright/test';
import { loginAs, startConversation } from './support/workspace';

/**
 * Spec 062 D19–D20 (thay dòng hoạt động Spec 025): vết theo thời gian của lượt agent gốc. Model scripted
 * (tests/e2e/model-scripts/run-activity.json) phát tóm tắt suy nghĩ giả ở lượt đầu của điều phối, rồi giao việc cho
 * chuyên viên phân tích (metrics_query) và trả lời. Xong: thẻ việc đã giao và dòng "@<agent con> xong" mở luồng của việc
 * với bước của agent con (nhãn đọc được, không có args thô); việc ghim trên khung soạn báo "Xong". Suy nghĩ của model không
 * bao giờ hiện (D20). Dòng "<agent> đang làm" lúc chạy chỉ sống vài giây nên không kiểm ở đây (Vitest của ActivityBlock kiểm).
 * Dữ liệu tổng hợp của Template `_sample`.
 */
const THOUGHT = 'Tóm tắt suy nghĩ E2E';
const ANSWER = 'Kết luận TIMELINE-E2E: đã tổng hợp số liệu đơn xuất trễ kho-a từ chuyên viên phân tích (dữ liệu tổng hợp).';

test('vết lượt chạy: thẻ việc, luồng của agent con; không hiện suy nghĩ; dựng lại sau khi tải lại', async ({ page }) => {
  await loginAs(page, 'user-sample-manager');
  await startConversation(page, 'Phân tích đơn xuất trễ kho-a giúp tôi (TIMELINE-E2E).', 'sample-orchestrator');

  const answer = page.getByRole('article', { name: 'Tin nhắn từ Điều phối rà soát kho' }).filter({ hasText: ANSWER });
  await expect(answer).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole('region', { name: 'Việc đang chạy của bạn' })
    .getByRole('button', { name: /^Việc #1: Phân tích đơn xuất trễ kho-a giúp tôi \(TIMELINE-E2E\)\. — Xong$/ })).toBeVisible();

  // Vết đã xong (cả sau khi tải lại): thẻ việc đã giao, dòng "@… xong" mở luồng của việc ở khung bên.
  const traceIsComplete = async () => {
    await expect(page.getByText(THOUGHT)).toHaveCount(0);
    const step = page.getByRole('region', { name: 'Việc Điều phối rà soát kho giao cho Phân tích số liệu kho' });
    await expect(step.getByRole('button', { name: /^Việc: TIMELINE-E2E: đọc số liệu đơn xuất trễ kho-a/ })).toBeVisible();
    await page.getByRole('button', { name: /^@Phân tích số liệu kho xong · TIMELINE-E2E/ }).click();
    const thread = page.getByRole('region', { name: 'Luồng · Phân tích số liệu kho' });
    await expect(thread).toContainText('Xong · 1 bước');
    await expect(thread.getByRole('button', { name: 'Đọc số liệu don-xuat-tre' })).toBeVisible();
    await expect(thread.getByRole('article', { name: 'Phân tích số liệu kho gửi kết quả' }))
      .toContainText('Đã đọc số liệu đơn xuất trễ kho-a bằng metrics_query (E2E).');
    await expect(thread).not.toContainText('metric_id');
    await thread.getByRole('button', { name: 'Đóng khung việc' }).click();
    await expect(thread).toBeHidden();
  };
  await traceIsComplete();
  await page.reload();
  await expect(answer).toBeVisible();
  await traceIsComplete();
});
