import { readFile } from 'node:fs/promises';
import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';
import { signIn } from './support/ux';
import { startConversation } from './support/workspace';

/**
 * Spec 140 §8b (north-star CV-12): file agent tạo có thẻ dưới câu trả lời; bấm tên mở hộp xem trước ngay trong app
 * (Markdown hiện đã định dạng, bảng hiện cột và dòng đầu), nút tải xuống ở thẻ và ở chân hộp. Model scripted
 * `tests/e2e/model-scripts/file-preview.json` gọi `files_save` hai lần (dữ liệu tổng hợp).
 */
const MANAGER = 'user-sample-manager';

test('xem trước file agent tạo: Markdown và bảng mở trong app, tải về từ hộp xem trước @goal:E1 @ns:CV-12', async ({ page }) => {
  await signIn(page, MANAGER);
  await startConversation(page, 'Tổng hợp tồn kho tuần thành file giúp tôi (PREVIEW-E2E).', 'sample-orchestrator');
  const answer = page.getByRole('article', { name: /^Tin nhắn từ / }).filter({ hasText: 'PREVIEW-E2E: đã lưu' });
  await expect(answer).toBeVisible({ timeout: 60_000 });
  await expect(answer.getByRole('button', { name: 'Tải về tong-hop.md' })).toBeVisible();
  // Dòng hoạt động nói đúng việc: lưu tệp, không phải đọc tệp.
  await expect(page.getByText(/^Lưu 2 tệp/).first()).toBeVisible();

  // Markdown: tiêu đề và chữ đậm hiện đã định dạng, không phải ký tự # và **.
  await answer.getByRole('button', { name: 'Xem trước tong-hop.md' }).click();
  let dialog = page.getByRole('dialog', { name: 'tong-hop.md' });
  await expect(dialog.getByRole('heading', { name: 'Tổng hợp tồn kho tuần' })).toBeVisible();
  await expect(dialog.getByTestId('file-preview-text').locator('strong')).toHaveText('kho-a');
  await expect(dialog.getByTestId('file-preview-text')).not.toContainText('**');
  // Cổng E4 (Spec 140 D15): hộp xem trước không có lỗi axe serious/critical.
  const axe = await new AxeBuilder({ page }).include('[role="dialog"]').withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
    .analyze();
  expect(axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => v.id)).toEqual([]);
  const downloading = page.waitForEvent('download');
  await dialog.getByRole('button', { name: 'Tải về tong-hop.md' }).click();
  const download = await downloading;
  expect(download.suggestedFilename()).toBe('tong-hop.md');
  expect(await readFile(await download.path(), 'utf8')).toContain('# Tổng hợp tồn kho tuần');
  await dialog.getByRole('button', { name: 'Đóng', exact: true }).first().click();
  await expect(dialog).toHaveCount(0);

  // Bảng: cột và các dòng đầu, số dòng.
  await answer.getByRole('button', { name: 'Xem trước ton-kho.csv' }).click();
  dialog = page.getByRole('dialog', { name: 'ton-kho.csv' });
  await expect(dialog.getByRole('columnheader')).toHaveText(['kho', 'so_luong', 'trang_thai']);
  await expect(dialog.getByRole('row')).toHaveCount(4);
  await expect(dialog.getByRole('row').nth(1)).toContainText('kho-a');
  await expect(dialog).toContainText('Hiện 3 / 3 dòng đầu');
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
});
