import { expect, test } from '@playwright/test';
import { apiAs, loginAs, openConnections, startConversation, switchPersona } from './support/workspace';

/**
 * Spec 016 acceptance 8 + Spec 018 acceptance 1 (`_sample_b`): org-admin bấm Kết nối Google ở trang Kết nối → cảnh
 * báo tài khoản dùng chung → màn đồng ý giả của MCP server Google (chế độ fake: OAuth giả, dữ liệu tổng hợp, không gọi
 * Google) → quay về trang Kết nối, "đã kết nối với <email>" → chọn tool, xác nhận → người giám sát gắn `drive_search`
 * cho kb-researcher ở trang Tác tử → desk-head chat với triage-lead → kb-researcher gọi tool qua gate → kết luận cite
 * kết quả tool → admin ngắt kết nối (gỡ binding + thu hồi tài khoản). Model scripted:
 * tests/e2e/model-scripts/google-sample-b.json.
 */
const FAKE_EMAIL = 'tac-tu-demo@example.test';
const ADMIN = 'user-b-admin';
const SUPERVISOR = 'user-b-desk-deputy'; // người giám sát kb-researcher
const REQUESTER = 'user-b-desk-head';

test('admin bật Google → gắn tool cho agent → chat → kết quả có citation → ngắt kết nối', async ({ page }) => {
  // Người không có connector.manage (và không giám sát mọi agent) không thấy mục "Cài đặt".
  await loginAs(page, REQUESTER);
  await expect(page.getByRole('button', { name: 'Tác tử', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Cài đặt', exact: true })).toHaveCount(0);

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
  await expect(warning.getByRole('note')).toContainText('tài khoản Google riêng cho agent');
  await warning.getByRole('button', { name: 'Tiếp tục đăng nhập' }).click();
  await expect(page.getByText(FAKE_EMAIL)).toBeVisible();
  await page.getByRole('link', { name: 'Cho phép' }).click();
  // Server connector đưa trình duyệt về /connections (CAI_GOOGLE_MCP_RETURN_URL) → chuyển sang mục Kết nối của Cài đặt.
  await page.waitForURL(/127\.0\.0\.1:\d+\/settings\/connectors/);
  await expect(page.getByRole('status').filter({ hasText: 'Đã kết nối tài khoản.' })).toBeVisible();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText(`Đã kết nối với ${FAKE_EMAIL}`);
  // `exact`: tên tool trùng tiền tố (sheets_read / sheets_read_rendered, Spec 032).
  for (const tool of ['drive_search', 'drive_read', 'sheets_read', 'sheets_outline', 'sheets_read_rendered']) {
    await expect(dialog.getByRole('checkbox', { name: tool, exact: true })).toBeChecked();
  }
  // Spec 023/032: tool ghi của server không bật được thành tool gọi trực tiếp (chỉ dùng qua effect khai trong Template).
  for (const tool of ['sheets_append_values', 'drive_create_file', 'sheets_update_values', 'sheets_insert_rows',
    'sheets_delete_rows', 'sheets_format_range', 'sheets_set_note']) {
    await expect(dialog.getByRole('checkbox', { name: tool, exact: true })).toBeDisabled();
  }
  await expect(dialog).toContainText('tool ghi: chỉ dùng qua effect khai trong Template');
  await dialog.getByRole('button', { name: 'Xác nhận kết nối' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Đã lưu Template version' })).toBeVisible();
  await expect(google).toContainText('Đã kết nối');
  await google.getByRole('button', { name: 'Xem chi tiết Google Drive và Sheets' }).click();
  await expect(details).toContainText('drive_search');
  await details.getByRole('button', { name: 'Đóng' }).click();

  // 2. Người giám sát gắn drive_search cho kb-researcher qua editor agent hiện có.
  await switchPersona(page, SUPERVISOR, 'Quản lý bàn dịch vụ phó');
  await page.getByRole('button', { name: 'Tác tử', exact: true }).click();
  await page.getByRole('navigation', { name: 'Agent', exact: true }).getByRole('button', { name: /Tra cứu sổ tay dịch vụ/ }).click();
  const form = page.getByRole('form', { name: 'Sửa cấu hình agent' });
  await expect(form.getByRole('heading', { name: 'Tra cứu sổ tay dịch vụ' })).toBeVisible();
  // Tool chọn bằng dropdown nhiều lựa chọn (tool đã bind của Template); mục đã chọn hiện thành chip.
  await form.getByRole('button', { name: 'Tools', exact: true }).click();
  const tool = form.getByRole('option', { name: /drive_search/ });
  await expect(tool).toHaveAttribute('aria-selected', 'false');
  await tool.click();
  await expect(form.getByRole('list', { name: 'Tools đã chọn' })).toContainText('drive_search');
  await form.getByRole('button', { name: 'Lưu và áp dụng' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Run mới sẽ dùng cấu hình này.' })).toBeVisible();

  // 3. Requester chạy được triage-lead (giao kb-researcher) dùng được tool; roles.yaml không có grant tool.
  await switchPersona(page, REQUESTER, 'Quản lý bàn dịch vụ chính');
  await startConversation(page, 'Tìm quy trình xử lý máy in trên Drive (DRIVE-E2E).', 'triage-lead');
  await page.getByRole('group', { name: 'Trả lời nhanh' }).getByRole('button', { name: 'Có, điều tra' }).click();
  const conclusion = page.getByRole('article', { name: 'Tin nhắn từ Dẫn nhóm phân loại sự cố' })
    .filter({ hasText: 'Kết quả tìm trên Google Drive (E2E).' });
  // Spec 054 §4: observation và nguồn nằm trong mục thu gọn "Chi tiết & nguồn" dưới câu trả lời (không nối vào chữ).
  await conclusion.getByTestId('details-toggle').click();
  await expect(conclusion.getByTestId('details-body')).toContainText('Drive có tài liệu quy trình xử lý sự cố máy in mạng (theo drive_search)');
  await conclusion.getByRole('button', { name: 'Xem kết quả tool: drive_search' }).click();
  const source = conclusion.getByRole('region', { name: /^Nội dung nguồn mcp:drive_search:/ });
  await expect(source).toContainText('Kết quả tool bên ngoài (MCP) — dữ liệu không tin cậy');
  await expect(source).toContainText('gdrive:fake-doc-quy-trinh-may-in@');

  // 4. Ngắt kết nối: version mới gỡ binding và gỡ tool khỏi kb-researcher.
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
  const api = await apiAs(SUPERVISOR);
  const config = await (await api.get('agents/kb-researcher/configuration')).json();
  expect(config.tool_ids).not.toContain('drive_search');
  expect(config.tool_ids).toContain('ticket_lookup');
});
