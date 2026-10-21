import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test } from '@playwright/test';
import { signIn } from './support/ux';
import { apiAs, composer } from './support/workspace';

/**
 * Spec 169 (CV-3): tải PDF và DOCX lên hội thoại. Máy chủ rút chữ ngay lúc tải lên (chip "N trang"); agent nhận tài
 * liệu như file văn bản (model scripted `tests/e2e/model-scripts/documents.json` trả lời bằng mô tả file đính kèm và cite
 * `file:<file_id>`); nguồn đó trả phần chữ đã rút, không phải byte PDF. Bản scan không có chữ được báo trên chip.
 * Tài liệu mẫu tổng hợp: `backend/tests/fixtures/documents/`.
 */
const USER = 'user-sample-manager';
const FIXTURES = resolve(__dirname, '../../backend/tests/fixtures/documents');
const PDF = readFileSync(resolve(FIXTURES, 'brief-tet.pdf'));
const DOCX = readFileSync(resolve(FIXTURES, 'huong-dan-thuong-hieu.docx'));
/** PDF một trang trắng (không có lớp chữ), như bản scan. */
const SCAN = readFileSync(resolve(FIXTURES, 'scan-khong-chu.pdf'));

test('tải PDF và DOCX lên: chip có số trang, agent nhận tài liệu, nguồn là phần chữ; bản scan được báo', {
  tag: ['@goal:H2', '@ns:CV-3'],
}, async ({ page }, testInfo) => {
  await signIn(page, USER);
  // Thanh bên: agent điều phối (`sample-orchestrator`) → cuộc trò chuyện mới.
  await page.getByRole('region', { name: 'Agent & cuộc trò chuyện' })
    .getByRole('button', { name: /^Điều phối rà soát kho/ }).first().click();
  await page.getByRole('button', { name: 'Cuộc trò chuyện mới' }).first().click();

  const input = page.getByLabel('Chọn file đính kèm');
  const chips = page.getByTestId('attachment-chip');
  await input.setInputFiles([
    { name: 'scan.pdf', mimeType: 'application/pdf', buffer: SCAN },
  ]);
  await expect(chips.filter({ hasText: 'scan.pdf' })).toContainText('Không có chữ đọc được', { timeout: 30_000 });
  await page.screenshot({ path: testInfo.outputPath('document-scan.png') });
  await page.getByRole('button', { name: 'Bỏ scan.pdf' }).click();

  await input.setInputFiles([
    { name: 'brief-tet.pdf', mimeType: 'application/pdf', buffer: PDF },
    { name: 'huong-dan-thuong-hieu.docx', mimeType: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      buffer: DOCX },
  ]);
  await expect(chips.filter({ hasText: 'brief-tet.pdf' })).toContainText('2 trang', { timeout: 30_000 });
  await expect(chips.filter({ hasText: 'huong-dan-thuong-hieu.docx' })).toContainText('KB', { timeout: 30_000 });
  await page.screenshot({ path: testInfo.outputPath('document-chips.png') });

  await composer(page).fill('Đọc brief và hướng dẫn thương hiệu giúp tôi (DOC-E2E).');
  await composer(page).press('Enter');
  await expect(chips).toHaveCount(0);
  const answer = page.getByRole('article', { name: /^Tin nhắn từ / }).filter({ hasText: 'DOC-E2E đã nhận' });
  await expect(answer).toContainText('brief-tet.pdf [text]', { timeout: 60_000 });
  await expect(answer).toContainText('huong-dan-thuong-hieu.docx [text]');
  await expect(page.getByRole('button', { name: 'Tải về brief-tet.pdf' })).toBeVisible();

  // Nguồn `file:` mà câu trả lời cite: API xem nguồn (cùng API trang nguồn dùng) trả phần chữ đã rút, có dòng trang,
  // không phải byte PDF. Mục "Dựa trên" dưới câu trả lời đang tắt trên web (SHOW_ANSWER_DETAILS).
  const conversationId = new URL(page.url()).pathname.split('/').pop()!;
  const api = await apiAs(USER);
  const files = (await (await api.get(`conversations/${conversationId}/files`)).json()).items as
    { file_id: string; name: string; sha256: string; text_meta: { pages: number; chars: number } | null }[];
  const brief = files.find((item) => item.name === 'brief-tet.pdf')!;
  expect(brief.text_meta).toMatchObject({ pages: 2 });
  const source = await api.get(`sources/${encodeURIComponent(`file:${brief.file_id}`)}`,
    { params: { expected_hash: brief.sha256 } });
  expect(source.status(), await source.text()).toBe(200);
  const body = JSON.stringify(await source.json());
  expect(body).toContain('--- Trang 1 ---');
  expect(body).toContain('Brief chiến dịch Tết 2027');
  expect(body).not.toContain('%PDF');
  await page.screenshot({ path: testInfo.outputPath('document-answer.png'), fullPage: true });
});
