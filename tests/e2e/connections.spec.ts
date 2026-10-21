import { expect, test } from '@playwright/test';
import {
  apiAs, editTemplateAgent, loginAs, openConnections, pickTemplateOptions, saveTemplate, startConversation, switchPersona,
  toasts,
} from './support/workspace';

/**
 * Spec 016 acceptance 8 + Spec 018 acceptance 1 (`_sample_b`): org-admin bấm Kết nối Google ở trang Kết nối → cảnh
 * báo tài khoản dùng chung → màn đồng ý giả của MCP server Google (chế độ fake: OAuth giả, dữ liệu tổng hợp, không gọi
 * Google) → quay về trang Kết nối, "đã kết nối với <email>" → chọn tool, xác nhận → org-admin gắn `drive_search` cho
 * kb-researcher trong trình sửa Template → desk-head chat với triage-lead → kb-researcher gọi tool qua gate → kết luận
 * cite kết quả tool → admin ngắt kết nối (Spec 092 §1: chỉ thu hồi tài khoản; binding và tool của agent giữ nguyên).
 * Model scripted:
 * tests/e2e/model-scripts/google-sample-b.json.
 */
const FAKE_EMAIL = 'tac-tu-demo@example.test';
const ADMIN = 'user-b-admin';
const REQUESTER = 'user-b-desk-head';

test('admin bật Google → gắn tool cho agent → chat → kết quả có citation → ngắt kết nối', async ({ page }) => {
  // Mục Kết nối của Cài đặt: ai cũng có tài khoản Google cá nhân; danh mục connector của org cần connector.manage
  // (API trả 403 nên trang không hiện khối này).
  await loginAs(page, REQUESTER);
  const catalog = page.waitForResponse((item) => /\/api\/v1\/connectors(\?|$)/.test(item.url()));
  await openConnections(page);
  expect((await catalog).status()).toBe(403);
  const mine = page.getByRole('region', { name: 'Tài khoản của bạn', exact: true });
  await expect(mine.getByRole('region', { name: 'Google Workspace cá nhân' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Danh mục connector' })).toHaveCount(0);
  await expect(page.getByRole('tab', { name: 'Khám phá' })).toHaveCount(0);

  // 1. org-admin bật connector Google: xem trước tool rồi xác nhận.
  await switchPersona(page, ADMIN, 'Quản trị org mẫu B');
  await openConnections(page);
  await page.getByRole('tab', { name: 'Khám phá' }).click();
  const google = page.getByRole('region', { name: 'Google Drive và Sheets' });
  // Spec 032: khối Corpus liệt kê corpus của Template (corpus fixture của `_sample_b` cố định, không làm mới được).
  const corpora = page.getByRole('region', { name: 'Corpus' });
  await expect(corpora.getByTestId('corpus-service-glossary')).toContainText('Cố định trong Template');
  await expect(corpora.getByRole('button', { name: /^Làm mới corpus/ })).toHaveCount(0);
  const details = page.getByRole('dialog', { name: 'Google Drive và Sheets', exact: true });
  await google.getByRole('button', { name: 'Xem chi tiết Google Drive và Sheets' }).click();
  await expect(details).toContainText('Chưa kết nối');
  await expect(details).toContainText('Truy cập được');
  await expect(details).toContainText('Chưa kết nối tài khoản');
  await details.getByRole('button', { name: 'Kết nối', exact: true }).click();
  // Cảnh báo tài khoản dùng chung (Q3) → màn đồng ý giả của server → quay về trang Kết nối.
  const warning = page.getByRole('dialog');
  await expect(warning.getByRole('note')).toContainText('tài khoản riêng cho agent');
  await warning.getByRole('button', { name: 'Tiếp tục đăng nhập' }).click();
  await expect(page.getByText(FAKE_EMAIL)).toBeVisible();
  await page.getByRole('link', { name: 'Cho phép' }).click();
  // Server connector đưa trình duyệt về /connections (CAI_GOOGLE_MCP_RETURN_URL) → chuyển sang mục Kết nối của Cài đặt.
  await page.waitForURL(/127\.0\.0\.1:\d+\/settings\/connectors/);
  await expect(toasts(page)).toContainText('Đã kết nối tài khoản.');
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText(`Đã kết nối với ${FAKE_EMAIL}`);
  // `exact`: tên tool trùng tiền tố (sheets_read / sheets_read_rendered, Spec 032).
  for (const tool of ['drive_search', 'drive_read', 'sheets_read', 'sheets_describe', 'sheets_read_rendered']) {
    await expect(dialog.getByRole('checkbox', { name: tool, exact: true })).toBeChecked();
  }
  // Spec 091 §4: tool ghi nằm trong nhóm "Cho phép thay đổi", không chọn sẵn; bật thì mỗi lần ghi chạy sau khi được duyệt.
  await expect(dialog.getByRole('checkbox', { name: 'Cho phép thay đổi dữ liệu qua connector này' })).not.toBeChecked();
  for (const tool of ['sheets_append_rows', 'drive_create_file', 'sheets_update_cells', 'sheets_insert_rows',
    'sheets_delete_rows', 'sheets_format_cells', 'sheets_set_note']) {
    await expect(dialog.getByRole('checkbox', { name: tool, exact: true })).not.toBeChecked();
  }
  await expect(dialog).toContainText('mỗi lần ghi chạy sau khi được duyệt');
  await dialog.getByRole('button', { name: 'Xác nhận kết nối' }).click();
  await expect(toasts(page)).toContainText('Đã lưu Template version');
  // Trạng thái kết nối và tool đã bật nằm trong chi tiết connector (thẻ danh mục chỉ có tên, mô tả, máy chủ).
  await google.getByRole('button', { name: 'Xem chi tiết Google Drive và Sheets' }).click();
  await expect(details).toContainText('Đã bật');
  await expect(details).toContainText(`Đã kết nối với ${FAKE_EMAIL}`);
  await expect(details).toContainText('drive_search');
  await details.getByRole('button', { name: 'Đóng' }).click();

  // 2. Gắn drive_search cho kb-researcher trong trình sửa Template (sửa agent cần agent.configure, người giám sát không
  // tự có): mở khóa agent → chọn tool → lưu kèm ghi chú thành version mới.
  const agent = await editTemplateAgent(page, 'Tra cứu sổ tay dịch vụ');
  await pickTemplateOptions(page, agent, 'Công cụ (tools)', ['drive_search']);
  await expect(agent.getByRole('list', { name: 'Công cụ (tools) đã chọn' })).toContainText('drive_search');
  await saveTemplate(page, 'E2E: gắn drive_search cho kb-researcher');

  // 3. Requester chạy được triage-lead (giao kb-researcher) dùng được tool; roles.yaml không có grant tool.
  await switchPersona(page, REQUESTER, 'Quản lý bàn dịch vụ chính');
  // Chế độ duyệt mặc định `auto` (Spec 054 §1) bỏ qua cổng "có điều tra không?": giao việc ngay.
  const url = await startConversation(page, 'Tìm quy trình xử lý máy in trên Drive (DRIVE-E2E).', 'triage-lead');
  const conclusion = page.getByRole('article', { name: 'Tin nhắn từ Dẫn nhóm phân loại sự cố' })
    .filter({ hasText: 'Kết quả tìm trên Google Drive (E2E).' });
  await expect(conclusion).toBeVisible();
  // Mục "Dựa trên" dưới câu trả lời đang tắt trên UI (SHOW_ANSWER_DETAILS, 11/10/2026): kiểm citation qua API của requester.
  const requesterApi = await apiAs(REQUESTER);
  const messages = (await (await requesterApi.get(`conversations/${url.split('/').pop()}/messages`)).json()).items;
  const answer = messages.find((item: { kind: string; text: string }) =>
    item.kind === 'result' && item.text === 'Kết quả tìm trên Google Drive (E2E).');
  const ref = answer.source_refs.find((item: { source_id: string }) => item.source_id.startsWith('mcp:drive_search:'));
  expect(answer.report.observations).toEqual([expect.objectContaining({
    statement: 'Drive có tài liệu quy trình xử lý sự cố máy in mạng (theo drive_search)', source_refs: [ref.source_id] })]);
  const source = await (await requesterApi.get(`sources/${encodeURIComponent(ref.source_id)}`,
    { params: { expected_hash: ref.content_hash } })).json();
  expect(source.kind).toBe('tool');
  expect(source.body).toContain('gdrive:fake-doc-quy-trinh-may-in@');
  await requesterApi.dispose();

  // 4. Ngắt kết nối (Spec 092 §1): thu hồi tài khoản, không ghi Template version; binding và tool của agent giữ nguyên.
  await switchPersona(page, ADMIN, 'Quản trị org mẫu B');
  await openConnections(page);
  await google.getByRole('button', { name: 'Xem chi tiết Google Drive và Sheets' }).click();
  await details.getByRole('button', { name: 'Ngắt kết nối', exact: true }).click();
  const confirm = page.getByRole('dialog', { name: 'Ngắt kết nối Google Drive và Sheets?' });
  await expect(confirm).toContainText(`Tài khoản ${FAKE_EMAIL} sẽ bị thu hồi quyền truy cập`);
  await confirm.getByRole('button', { name: 'Ngắt kết nối', exact: true }).click();
  await page.getByRole('tab', { name: 'Khám phá' }).click();
  await google.getByRole('button', { name: 'Xem chi tiết Google Drive và Sheets' }).click();
  await expect(details).toContainText('Chưa kết nối tài khoản');
  const api = await apiAs(ADMIN);
  const config = await (await api.get('agents/kb-researcher/configuration')).json();
  expect(config.tool_ids).toEqual(expect.arrayContaining(['drive_search', 'ticket_lookup']));
  await api.dispose();
});
