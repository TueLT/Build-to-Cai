import { randomUUID } from 'node:crypto';
import { expect, t, test, tKey, tPattern } from './support/journey';
import { apiAs, loginAs, openConnections, setAccountMode, startConversation, switchPersona, toasts } from './support/workspace';

/**
 * Spec 016 acceptance 8 + Spec 018 acceptance 1 (`_sample_b`), theo chuẩn connector (Spec 130/131): người không có
 * connector.manage chỉ thấy tài khoản của mình → org-admin đổi Google sang "Dùng chung của tổ chức" (Spec 175: hộp xác nhận
 * nói hệ quả) → bấm Kết nối Google → cảnh báo tài khoản dùng chung → màn đồng
 * ý giả của connector kit (chế độ fake: OAuth giả, dữ liệu tổng hợp, không gọi Google) → quay về Cài đặt › Kết nối, chọn
 * tool, xác nhận → thẻ khỏe, chi tiết liệt kê tài khoản → admin gắn `drive_search` cho kb-researcher (API) → desk-head
 * chat với triage-lead → kb-researcher gọi tool qua gate → kết luận cite kết quả tool → admin ngắt kết nối (thu hồi tài
 * khoản; connector đang dùng nên agent giữ tool, Spec 092). Model scripted: tests/e2e/model-scripts/google-sample-b.json.
 */
const FAKE_EMAIL = 'tac-tu-demo@example.test';
/** Tên connector lấy từ danh mục connector của deployment (dữ liệu, không dịch). */
const GOOGLE = 'Google Workspace';
const GOOGLE_ID = 'google-workspace';
const ADMIN = 'user-b-admin';
const SUPERVISOR = 'user-b-desk-deputy'; // người giám sát kb-researcher
const REQUESTER = 'user-b-desk-head';
const TRIAGE = 'Dẫn nhóm phân loại sự cố';

test('admin đổi Google sang Dùng chung → bật → gắn tool cho agent → chat → kết quả có citation → ngắt kết nối', {
  tag: ['@goal:J2'],
}, async ({ page }) => {
  // Bắt đầu từ mặc định của danh mục E2E (Của từng người): spec khác dùng chung DB có thể đã đổi.
  await setAccountMode(ADMIN, GOOGLE_ID, 'personal');
  // Spec chạy trước trên cùng DB E2E (connect-card, consent-card, connections-picker) có thể đã bật `drive_search` của
  // Google ở chế độ Của từng người: connector đang được dùng thì kết nối tài khoản của tổ chức chỉ là kết nối (Spec 092),
  // không mở hộp chọn tool.
  const preset = ((await (await (await apiAs(ADMIN)).get('connectors')).json()).items as
    { connector_id: string; enabled: boolean }[]).find((item) => item.connector_id === GOOGLE_ID)?.enabled ?? false;
  // Người không có connector.manage chỉ thấy tài khoản của chính mình ở Cài đặt › Kết nối, không thấy danh mục connector.
  await loginAs(page, REQUESTER);
  await openConnections(page);
  await expect(page.getByRole('heading', { name: t('Tài khoản của bạn'), exact: true })).toBeVisible();
  await expect(page.getByRole('tab', { name: t('Khám phá') })).toHaveCount(0);

  // 1. org-admin bật connector Google: xem trước tool rồi xác nhận.
  await switchPersona(page, ADMIN, 'Quản trị org mẫu B');
  await openConnections(page);
  await page.getByRole('tab', { name: t('Khám phá') }).click();
  // Thẻ trong lưới quản trị: ở chế độ Của từng người phần "Tài khoản của bạn" cũng có một thẻ cùng tên.
  const google = page.getByRole('list', { name: t('Danh mục connector') }).getByRole('region', { name: GOOGLE });
  const details = page.getByRole('dialog', { name: GOOGLE, exact: true });
  await google.getByRole('button', { name: t('Xem chi tiết {{name}}', { name: GOOGLE }) }).click();
  await expect(details).toContainText(t('Truy cập được'));
  // Spec 175: chọn tài khoản agent dùng — Của từng người (mặc định) → Dùng chung của tổ chức, qua hộp xác nhận.
  const choice = details.getByRole('group', { name: t('Agent dùng tài khoản nào') });
  await expect(choice.getByRole('radio', { name: new RegExp(tKey('connections.mode.personal')) })).toBeChecked();
  await page.screenshot({ path: test.info().outputPath('00-account-mode.png') });
  await choice.getByRole('radio', { name: new RegExp(t('Dùng chung của tổ chức')) }).click(); // mở hộp xác nhận, radio chỉ đổi sau khi xác nhận
  const switching = page.getByRole('dialog', { name: t('Đổi sang "{{mode}}"?', { mode: t('Dùng chung của tổ chức') }) });
  await expect(switching).toContainText(t('Tổ chức chưa kết nối tài khoản: sau khi đổi, bấm Kết nối để agent dùng được.'));
  await switching.getByRole('button', { name: t('Đổi chế độ') }).click();
  await expect(toasts(page).getByText(t('Đã đổi sang "{{mode}}".', { mode: t('Dùng chung của tổ chức') }))).toBeVisible();
  await expect(details.getByRole('group', { name: t('Agent dùng tài khoản nào') })
    .getByRole('radio', { name: new RegExp(t('Dùng chung của tổ chức')) })).toBeChecked();
  // Spec 176: kho tri thức đã tháo; trang Kết nối không còn khối Corpus dù `_sample_b` còn corpus cũ.
  await expect(page.getByTestId('corpus-service-glossary')).toHaveCount(0);
  await expect(details).toContainText(t('Chưa kết nối tài khoản'));
  await details.getByRole('button', { name: tKey('connections.connect'), exact: true }).click();
  // Cảnh báo tài khoản dùng chung (Q3) → màn đồng ý giả của server → quay về trang Kết nối.
  const warning = page.getByRole('dialog');
  await expect(warning.getByRole('note')).toContainText(t('Nên dùng một tài khoản riêng cho agent (ví dụ tài khoản Google hoặc trang dành riêng cho agent). Agent thấy toàn bộ những gì tài khoản này thấy, và mọi người dùng được agent có tool này đều thấy như vậy. Chỉ share cho tài khoản đó tài liệu dành cho agent.'));
  await warning.getByRole('button', { name: t('Tiếp tục đăng nhập') }).click();
  // Màn đồng ý giả của connector kit (Spec 131, trang của server, chỉ tiếng Việt): mỗi tài khoản giả một dòng
  // "Cho phép bằng <email>".
  const allow = page.getByRole('link', { name: `Cho phép bằng ${FAKE_EMAIL}` });
  await expect(allow).toBeVisible();
  await allow.click();
  // Server connector đưa trình duyệt về /connections (CAI_GOOGLE_MCP_RETURN_URL) → chuyển sang mục Kết nối của Cài đặt.
  await page.waitForURL(/127\.0\.0\.1:\d+\/settings\/connectors/);
  await expect(toasts(page).getByText(t('Đã kết nối tài khoản.'))).toBeVisible();
  const dialog = page.getByRole('dialog');
  if (preset) await expect(dialog).toHaveCount(0);
  else {
    await expect(dialog).toContainText(t('Đã kết nối với {{email}}', { email: FAKE_EMAIL }));
    // `exact`: tên tool trùng tiền tố (sheets_read / sheets_read_rendered, Spec 032).
    for (const tool of ['drive_search', 'drive_read', 'sheets_read', 'sheets_describe', 'sheets_read_rendered']) {
      await expect(dialog.getByRole('checkbox', { name: tool, exact: true })).toBeChecked();
    }
    // Spec 091: tool ghi bật được nhưng không chọn sẵn (admin chủ động bật; mỗi lần ghi chờ duyệt).
    for (const tool of ['sheets_append_rows', 'drive_create_file', 'sheets_update_cells', 'sheets_insert_rows',
      'sheets_delete_rows', 'sheets_format_cells', 'sheets_set_note']) {
      const box = dialog.getByRole('checkbox', { name: tool, exact: true });
      await expect(box).toBeEnabled();
      await expect(box).not.toBeChecked();
    }
    await dialog.getByRole('button', { name: t('Xác nhận kết nối') }).click();
    await expect(toasts(page).getByText(tPattern('Đã lưu Template version {{version}}.'))).toBeVisible();
  }
  // Connector đã bật nằm ở tab "Của org"; chi tiết liệt kê tài khoản (Spec 130/131: nhãn, mặc định, sức khỏe) và tool.
  await page.getByRole('tab', { name: t('Của org') }).click();
  // Thẻ khỏe chỉ có dấu ✓ (không còn nút ＋ Kết nối, không có huy hiệu vấn đề); huy hiệu duy nhất là chế độ (Spec 175).
  await expect(google.getByRole('button', { name: tKey('connections.connect'), exact: true })).toHaveCount(0);
  await expect(google.locator('.badge')).toHaveText([tKey('connections.mode.badge.shared')]);
  await google.getByRole('button', { name: t('Xem chi tiết {{name}}', { name: GOOGLE }) }).click();
  await expect(details).toContainText('drive_search');
  await expect(details).toContainText(FAKE_EMAIL);
  await page.screenshot({ path: test.info().outputPath('01-google-connected.png') });
  await details.getByRole('button', { name: t('Đóng') }).click();

  // 2. Admin gắn drive_search cho kb-researcher (API cấu hình agent; editor agent có test riêng), trừ khi spec trước đã gắn.
  const admin = await apiAs(ADMIN);
  const config = await (await admin.get('agents/kb-researcher/configuration')).json();
  if (!config.tool_ids.includes('drive_search')) {
    const revision = await admin.post('agents/kb-researcher/configuration-revisions', {
      headers: { 'Idempotency-Key': randomUUID() }, data: {
        name: config.name, description: config.description, role: config.role, instructions: config.instructions,
        model_ref: config.model_ref, skill_ids: config.skill_ids, delegate_agent_ids: config.delegate_agent_ids,
        expected_version: config.version, tool_ids: [...config.tool_ids, 'drive_search'] } });
    expect(revision.ok(), await revision.text()).toBe(true);
  }

  // 3. Requester chạy được triage-lead (giao kb-researcher) dùng được tool; roles.yaml không có grant tool.
  await switchPersona(page, REQUESTER, 'Quản lý bàn dịch vụ chính');
  // Helper chung chọn agent theo `data-agent-id`: tên dòng agent có thêm số cuộc trò chuyện khi người này đã chat với
  // agent đó ở spec chạy trước (cùng DB E2E).
  await startConversation(page, 'Tìm quy trình xử lý máy in trên Drive (DRIVE-E2E).', 'triage-lead');
  const conclusion = page.getByRole('article', { name: t('Tin nhắn từ {{name}}', { name: TRIAGE }) })
    .filter({ hasText: 'Kết quả tìm trên Google Drive (E2E).' });
  // Chờ cả run con gọi Drive và run gốc tổng hợp; không dùng timeout UI mặc định 20 giây cho công việc bất đồng bộ này.
  await expect(conclusion).toBeVisible({ timeout: 60_000 });
  // Chi tiết & nguồn đang ẩn dưới câu trả lời (SHOW_ANSWER_DETAILS); kết luận vẫn cite kết quả drive_search của run con.
  const requester = await apiAs(REQUESTER);
  const conversationId = new URL(page.url()).pathname.split('/').pop();
  const messages = (await (await requester.get(`conversations/${conversationId}/messages`)).json()).items as
    { text?: string | null; source_refs: { source_id: string }[] }[];
  const cited = messages.find((m) => m.text?.includes('Kết quả tìm trên Google Drive (E2E).'));
  expect(cited?.source_refs.map((ref) => ref.source_id)).toEqual(
    expect.arrayContaining([expect.stringMatching(/^mcp:drive_search:/)]));

  // 4. Ngắt kết nối connector đang được dùng (Spec 092): chỉ thu hồi tài khoản, agent giữ tool và binding.
  await switchPersona(page, ADMIN, 'Quản trị org mẫu B');
  await openConnections(page);
  await google.getByRole('button', { name: t('Xem chi tiết {{name}}', { name: GOOGLE }) }).click();
  await details.getByRole('button', { name: t('Ngắt kết nối'), exact: true }).click();
  const confirm = page.getByRole('dialog', { name: t('Ngắt kết nối {{name}}?', { name: GOOGLE }) });
  await expect(confirm).toContainText(t('Tài khoản {{email}} sẽ bị thu hồi quyền truy cập và xóa khỏi máy chủ connector. Những gì agent đã lấy về trước đó (tin nhắn, file, kết quả trong cuộc trò chuyện) vẫn giữ nguyên.', { email: FAKE_EMAIL }));
  await confirm.getByRole('button', { name: t('Ngắt kết nối'), exact: true }).click();
  await page.getByRole('tab', { name: t('Khám phá') }).click();
  await google.getByRole('button', { name: t('Xem chi tiết {{name}}', { name: GOOGLE }) }).click();
  await expect(details).toContainText(t('Chưa kết nối tài khoản'));
  const after = await (await (await apiAs(SUPERVISOR)).get('agents/kb-researcher/configuration')).json();
  expect(after.tool_ids).toEqual(expect.arrayContaining(['drive_search', 'ticket_lookup']));
  await setAccountMode(ADMIN, GOOGLE_ID, 'personal');
});
