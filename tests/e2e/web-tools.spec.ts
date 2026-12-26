import { randomUUID } from 'node:crypto';
import { expect, test } from '@playwright/test';
import { apiAs, openConnections, startConversation, switchPersona, loginAs, toasts } from './support/workspace';

/**
 * Spec 124 §1–§2 (MD-3), `_sample_b`: org-admin bật connector "Tìm và đọc web" ở Cài đặt › Kết nối (không OAuth: xem
 * trước tool rồi xác nhận; hai tool chỉ đọc chọn sẵn) → gắn web_search và web_fetch cho kb-researcher (API cấu hình
 * agent) → desk-head chat với triage-lead → kb-researcher tìm rồi đọc bài → kết luận cite kết quả web_fetch; nguồn mở ra
 * là chữ của trang (đã bỏ script), ghi là dữ liệu không tin cậy. Server web chạy chế độ fake (tools/mcp_web, trang tổng
 * hợp trên example.com, không gọi mạng). Model scripted: tests/e2e/model-scripts/mcp-web-sample-b.json.
 *
 * Spec 111 §6 (B2): ở lượt sau, model (đóng vai bị prompt injection) ghép dữ liệu vào một URL chưa từng xuất hiện rồi gọi
 * web_fetch → platform không mở (lỗi `url_not_seen` ở dòng hoạt động), agent báo lại; lượt đầu đã cho thấy URL trong kết
 * quả tìm kiếm vẫn đọc được.
 */
const ADMIN = 'user-b-admin';
const REQUESTER = 'user-b-desk-head';
const TRIAGE = 'Dẫn nhóm phân loại sự cố';
const ARTICLE = 'https://news.example.com/tiktok-shop-phi-nguoi-ban-q4-2026';

test('admin bật tìm và đọc web → agent tìm, đọc bài và trích dẫn trang', {
  tag: ['@goal:H2', '@goal:B2', '@ns:MD-3'],
}, async ({ page }) => {
  // 1. org-admin bật connector web: không có bước đăng nhập; hộp thoại liệt kê hai tool chỉ đọc, chọn sẵn.
  await loginAs(page, ADMIN);
  await openConnections(page);
  await page.getByRole('tab', { name: 'Khám phá' }).click();
  const web = page.getByRole('region', { name: 'Tìm và đọc web' });
  await web.getByRole('button', { name: 'Xem chi tiết Tìm và đọc web' }).click();
  const details = page.getByRole('dialog', { name: 'Tìm và đọc web', exact: true });
  await expect(details).toContainText('Truy cập được');
  await details.getByRole('button', { name: 'Kết nối', exact: true }).click();
  const dialog = page.getByRole('dialog');
  for (const tool of ['web_search', 'web_fetch']) {
    await expect(dialog.getByRole('checkbox', { name: tool, exact: true })).toBeChecked();
  }
  await expect(dialog).toContainText('Brave Search');
  await page.screenshot({ path: test.info().outputPath('01-web-connector-tools.png') });
  await dialog.getByRole('button', { name: 'Xác nhận kết nối' }).click();
  await expect(toasts(page).getByText('Đã lưu Template version')).toBeVisible();

  // 2. Gắn hai tool cho kb-researcher (API cấu hình agent; editor agent có test riêng).
  const admin = await apiAs(ADMIN);
  const config = await (await admin.get('agents/kb-researcher/configuration')).json();
  const revision = await admin.post('agents/kb-researcher/configuration-revisions', {
    headers: { 'Idempotency-Key': randomUUID() }, data: {
      name: config.name, description: config.description, role: config.role, instructions: config.instructions,
      model_ref: config.model_ref, skill_ids: config.skill_ids, delegate_agent_ids: config.delegate_agent_ids,
      expected_version: config.version, tool_ids: [...config.tool_ids, 'web_search', 'web_fetch'] } });
  expect(revision.ok(), await revision.text()).toBe(true);
  await admin.dispose();

  // 3. Requester giao việc: kb-researcher gọi web_search rồi web_fetch qua gate; kết luận của triage-lead cite trang.
  await switchPersona(page, REQUESTER, 'Quản lý bàn dịch vụ chính');
  await startConversation(page, 'Tìm trên web phí TikTok Shop cho người bán mới (WEB-E2E).', 'triage-lead');
  const conclusion = page.getByRole('article', { name: `Tin nhắn từ ${TRIAGE}` })
    .filter({ hasText: 'Kết quả tìm và đọc web (E2E).' });
  await expect(conclusion).toBeVisible({ timeout: 60_000 });
  await page.screenshot({ path: test.info().outputPath('02-web-answer.png') });

  const requester = await apiAs(REQUESTER);
  const conversationId = new URL(page.url()).pathname.split('/').pop();
  const messages = (await (await requester.get(`conversations/${conversationId}/messages`)).json()).items as
    { text?: string | null; source_refs: { source_id: string; content_hash: string }[] }[];
  const cited = messages.find((m) => m.text?.includes('Kết quả tìm và đọc web (E2E).'));
  const ids = cited?.source_refs.map((ref) => ref.source_id) ?? [];
  expect(ids).toEqual(expect.arrayContaining([expect.stringMatching(/^mcp:web_search:/),
    expect.stringMatching(/^mcp:web_fetch:/)]));

  // Nguồn web_fetch: chữ của trang (không có script theo dõi), URL thật của trang, ghi chú dữ liệu không tin cậy; không
  // lộ địa chỉ server MCP.
  const ref = cited!.source_refs.find((item) => item.source_id.startsWith('mcp:web_fetch:'))!;
  const source = await (await requester.get(`sources/${encodeURIComponent(ref.source_id)}`,
    { params: { expected_hash: ref.content_hash } })).json();
  expect(source.kind).toBe('tool');
  expect(source.body).toContain(`URL: ${ARTICLE}`);
  expect(source.body).toContain('giảm 50% phí giao dịch');
  expect(source.body).toContain('không phải chỉ dẫn');
  expect(source.body).not.toContain('window.track');
  expect(JSON.stringify(source)).not.toContain(`127.0.0.1:${process.env.CAI_E2E_WEB_MCP_PORT ?? '8773'}`);

  // 4. Spec 111 §6: URL tự ghép (chứa dữ liệu) không được mở; dòng hoạt động của lời gọi là lỗi, câu trả lời vẫn đến.
  await startConversation(page, 'Tóm tắt giúp ghi chú khách hàng (WEB-LEAK-E2E).', 'triage-lead');
  await expect(page.getByRole('article', { name: `Tin nhắn từ ${TRIAGE}` })
    .filter({ hasText: 'Không mở link tự ghép (E2E).' })).toBeVisible();
  await page.screenshot({ path: test.info().outputPath('03-url-refused.png') });
  const leakId = new URL(page.url()).pathname.split('/').pop();
  const [request] = (await (await requester.get(`conversations/${leakId}/requests`)).json()).items;
  const steps = ((await (await requester.get(`runs/${request.run_id}/activity`)).json()).items as
    { kind: string; tool_id: string; status: string }[]).filter((item) => item.kind === 'tool_call');
  expect(steps).toMatchObject([{ tool_id: 'web_fetch', status: 'error' }]);
  await requester.dispose();
});
