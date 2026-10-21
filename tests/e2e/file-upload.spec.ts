import { expect, test } from '@playwright/test';
import { signIn } from './support/ux';
import { composer } from './support/workspace';

/**
 * Spec 026: tải file lên hội thoại. Model scripted (tests/e2e/model-scripts/file-upload.json) trả lời bằng mô tả file
 * đính kèm mà agent thấy trong context (tên, số dòng/cột, tên cột) và cite `file:<file_id>`. File tổng hợp tạo ngay
 * trong test; Template `_sample`.
 */
const CSV = Buffer.from('kho,so_luong\nkho-a,10\nkho-b,7\nkho-a,3\n', 'utf8');

test('tải CSV lên, hỏi agent: agent thấy bảng, tin nhắn hiện file; file sai loại bị từ chối rõ ràng', async ({ page }) => {
  await signIn(page, 'user-sample-manager');
  // Thanh bên: agent điều phối (`sample-orchestrator`) → cuộc trò chuyện mới.
  await page.getByRole('region', { name: 'Agent & cuộc trò chuyện' })
    .getByRole('button', { name: /^Điều phối rà soát kho/ }).first().click();
  await page.getByRole('button', { name: 'Cuộc trò chuyện mới' }).first().click();

  const input = page.getByLabel('Chọn file đính kèm');
  // Sai loại (chặn ở web) và giả đuôi (backend kiểm nội dung thật) đều báo lỗi trên chip.
  await input.setInputFiles([
    { name: 'trinh-chieu.pptx', mimeType: 'application/vnd.ms-powerpoint', buffer: Buffer.from('PK') },
    { name: 'anh.png', mimeType: 'image/png', buffer: CSV },
  ]);
  const chips = page.getByTestId('attachment-chip');
  await expect(chips.filter({ hasText: 'trinh-chieu.pptx' })).toContainText('chỉ nhận CSV, XLSX, TXT, MD, JSON, PNG, JPG, PDF, DOCX');
  await expect(chips.filter({ hasText: 'anh.png' })).toContainText('nội dung không đúng định dạng của đuôi file');
  await page.getByRole('button', { name: 'Bỏ trinh-chieu.pptx' }).click();
  await page.getByRole('button', { name: 'Bỏ anh.png' }).click();

  await input.setInputFiles({ name: 'ton-kho.csv', mimeType: 'text/csv', buffer: CSV });
  await expect(chips.filter({ hasText: 'ton-kho.csv' })).toContainText('38 B');
  await expect(page).toHaveURL(/\/conversations\/(?!new)[^/]+$/);
  await composer(page).fill('Tóm tắt file đính kèm giúp tôi (FILE-E2E).');
  await composer(page).press('Enter');
  await expect(chips).toHaveCount(0);

  const answer = page.getByRole('article', { name: 'Tin nhắn từ Điều phối rà soát kho' })
    .filter({ hasText: 'FILE-E2E đã nhận' });
  await expect(answer).toContainText('ton-kho.csv [table, 3 dòng, 2 cột (kho, so_luong)]', { timeout: 60_000 });
  // Tin nhắn của người dùng hiện file đính kèm (bấm để tải về).
  await expect(page.getByRole('button', { name: 'Tải về ton-kho.csv' })).toBeVisible();

  // Panel file của hội thoại liệt kê file để đính kèm lại.
  await page.getByRole('button', { name: 'Mở công cụ soạn tin' }).click();
  await page.getByRole('menuitem', { name: 'File của cuộc trò chuyện' }).click();
  const panel = page.getByRole('dialog', { name: 'File của cuộc trò chuyện' });
  await expect(panel).toContainText('ton-kho.csv');
  await expect(panel).toContainText('3 dòng × 2 cột');
});
