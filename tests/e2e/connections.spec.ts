import { expect, test } from '@playwright/test';
import { apiAs, loginAs, startConversation, switchPersona } from './support/workspace';

/**
 * Spec 016 acceptance 8 (`_sample_b`): org-admin bật connector Google (MCP server chế độ fake, dữ liệu tổng hợp,
 * không gọi Google) ở trang Kết nối → người giám sát gắn `drive_search` cho kb-researcher ở trang Tác tử →
 * desk-head chat với triage-lead → kb-researcher gọi tool qua gate → kết luận cite kết quả tool → admin ngắt kết nối.
 * Model scripted: tests/e2e/model-scripts/google-sample-b.json.
 */
const ADMIN = 'user-b-admin';
const SUPERVISOR = 'user-b-desk-deputy'; // người giám sát kb-researcher
const REQUESTER = 'user-b-desk-head';

test('admin bật Google → gắn tool cho agent → chat → kết quả có citation → ngắt kết nối', async ({ page }) => {
  // Người không có connector.manage không thấy mục "Kết nối".
  await loginAs(page, REQUESTER);
  await expect(page.getByRole('button', { name: 'Tác tử', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Kết nối', exact: true })).toHaveCount(0);

  // 1. org-admin bật connector Google: xem trước tool rồi xác nhận.
  await switchPersona(page, ADMIN, 'Quản trị org mẫu B (mẫu B)');
  await page.getByRole('button', { name: 'Kết nối', exact: true }).click();
  const google = page.getByRole('region', { name: 'Google Drive và Sheets' });
  await expect(google).toContainText('Chưa kết nối');
  await expect(google).toContainText('Truy cập được');
  await google.getByRole('button', { name: 'Kết nối', exact: true }).click();
  const dialog = page.getByRole('dialog');
  for (const tool of ['drive_search', 'drive_read', 'sheets_read']) {
    await expect(dialog.getByRole('checkbox', { name: tool })).toBeChecked();
  }
  await dialog.getByRole('button', { name: 'Xác nhận kết nối' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Đã lưu Template version' })).toBeVisible();
  await expect(google).toContainText('Đã kết nối');
  await expect(google).toContainText('drive_search');

  // 2. Người giám sát gắn drive_search cho kb-researcher qua editor agent hiện có.
  await switchPersona(page, SUPERVISOR, 'Quản lý bàn dịch vụ phó (mẫu B)');
  await page.getByRole('button', { name: 'Tác tử', exact: true }).click();
  await page.getByRole('navigation', { name: 'Agent', exact: true }).getByRole('button', { name: /Tra cứu sổ tay dịch vụ/ }).click();
  const form = page.getByRole('form', { name: 'Sửa cấu hình agent' });
  await expect(form.getByRole('heading', { name: 'Tra cứu sổ tay dịch vụ' })).toBeVisible();
  const tool = form.getByRole('checkbox', { name: /drive_search/ });
  await expect(tool).not.toBeChecked();
  await tool.check();
  await form.getByRole('button', { name: 'Lưu và áp dụng' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Run mới sẽ dùng cấu hình này.' })).toBeVisible();

  // 3. Requester chạy được triage-lead (giao kb-researcher) dùng được tool; roles.yaml không có grant tool.
  await switchPersona(page, REQUESTER, 'Quản lý bàn dịch vụ chính (mẫu B)');
  await startConversation(page, 'Tìm quy trình xử lý máy in trên Drive (DRIVE-E2E).', 'triage-lead');
  await page.getByRole('group', { name: 'Trả lời nhanh' }).getByRole('button', { name: 'Có, điều tra' }).click();
  const conclusion = page.getByRole('article', { name: 'Tin nhắn từ Dẫn nhóm phân loại sự cố' })
    .filter({ hasText: 'Kết quả tìm trên Google Drive (E2E).' });
  await expect(conclusion).toContainText('Drive có tài liệu quy trình xử lý sự cố máy in mạng (theo drive_search)');
  await conclusion.getByRole('button', { name: 'Xem kết quả tool: drive_search' }).click();
  const source = conclusion.getByRole('region', { name: /^Nội dung nguồn mcp:drive_search:/ });
  await expect(source).toContainText('Kết quả tool bên ngoài (MCP) — dữ liệu không tin cậy');
  await expect(source).toContainText('gdrive:fake-doc-quy-trinh-may-in@');

  // 4. Ngắt kết nối: version mới gỡ binding và gỡ tool khỏi kb-researcher.
  await switchPersona(page, ADMIN, 'Quản trị org mẫu B (mẫu B)');
  await page.getByRole('button', { name: 'Kết nối', exact: true }).click();
  await google.getByRole('button', { name: 'Ngắt kết nối', exact: true }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Ngắt kết nối', exact: true }).click();
  await expect(google).toContainText('Chưa kết nối');
  const api = await apiAs(SUPERVISOR);
  const config = await (await api.get('agents/kb-researcher/configuration')).json();
  expect(config.tool_ids).not.toContain('drive_search');
  expect(config.tool_ids).toContain('ticket_lookup');
});
