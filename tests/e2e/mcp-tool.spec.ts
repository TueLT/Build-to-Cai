import { expect, openNav, t, tKey, test } from './support/journey';
import { apiAs, loginAs, startConversation } from './support/workspace';

/**
 * Spec 012 (MCP M1, `_sample_b`): triage-lead giao kb-researcher → kb-researcher gọi tool MCP
 * `ticket_lookup` qua gate `tool.execute` (fixture MCP server trong repo) → report cite kết quả tool →
 * requester đọc được kết quả tool qua API nguồn. Tab Template liệt kê tool của Template.
 * Model scripted: tests/e2e/model-scripts/mcp-sample-b.json.
 */
// Hành trình J3 của plan production: giao việc cho đội agent và nhận kết quả có nguồn.
test('agent gọi tool MCP qua gate → trích dẫn và xem kết quả tool', { tag: '@goal:J3' }, async ({ page }) => {
  await loginAs(page, 'user-b-desk-head');
  const url = await startConversation(page, 'Tra giúp ticket TCK-1001 trên bàn dịch vụ.', 'triage-lead');
  // Chế độ duyệt mặc định `auto` (Spec 054 §1) bỏ qua cổng "có điều tra không?" của _sample_b: giao việc ngay.
  const conclusion = page.getByRole('article', { name: t('Tin nhắn từ {{name}}', { name: 'Dẫn nhóm phân loại sự cố' }) })
    .filter({ hasText: 'Kết quả tra ticket qua MCP (E2E).' });
  await expect(conclusion).toBeVisible();

  // Citation MCP: mục "Dựa trên" dưới câu trả lời đang tắt trên UI (SHOW_ANSWER_DETAILS, 11/10/2026), nên kiểm qua API
  // bằng quyền của requester: claim cite đúng lần gọi tool, nguồn mở ra là kết quả tool (`kind: tool`, UI ghi là dữ liệu
  // không tin cậy), không lộ URL server MCP.
  const api = await apiAs('user-b-desk-head');
  const conversationId = url.split('/').pop();
  const messages = (await (await api.get(`conversations/${conversationId}/messages`)).json()).items;
  const answer = messages.find((item: { kind: string; text: string }) =>
    item.kind === 'result' && item.text === 'Kết quả tra ticket qua MCP (E2E).');
  const ref = answer.source_refs.find((item: { source_id: string }) => item.source_id.startsWith('mcp:ticket_lookup:'));
  expect(ref).toMatchObject({ provider: 'mcp', source_kind: 'data' });
  expect(answer.report.observations).toEqual([expect.objectContaining({
    statement: 'Ticket TCK-1001 đang mở, ưu tiên cao (theo ticket_lookup)', source_refs: [ref.source_id] })]);
  const source = await (await api.get(`sources/${encodeURIComponent(ref.source_id)}`,
    { params: { expected_hash: ref.content_hash } })).json();
  expect(source.kind).toBe('tool');
  expect(source.body).toContain('ticket_id: TCK-1001');
  expect(source.body).toContain('Máy in mạng tầng 3 mất kết nối lặp lại');
  expect(JSON.stringify(source)).not.toContain(`127.0.0.1:${process.env.CAI_E2E_MCP_PORT ?? '8765'}`);

  // Template: tool MCP kèm risk tier và tên tool phía server.
  const template = await (await api.get('templates/current')).json();
  const tool = template.tools.find((item: { tool_id: string }) => item.tool_id === 'ticket_lookup');
  expect(tool).toMatchObject({ connector: 'mcp', remote_tool: 'lookup_ticket', risk_tier: 'R', builtin: false });
  await api.dispose();

  // Tab Template (trang Thành viên): tool gộp theo nhóm (thẻ "MCP", TemplateCatalog từ commit 71c10d8); mở thẻ thấy
  // tool của Template kèm mô tả. Risk tier và tool phía server kiểm ở API bên trên (UI mới không hiện hai trường này).
  await openNav(page);
  await page.getByRole('button', { name: t('Thành viên'), exact: true }).click();
  await page.getByRole('tab', { name: t('Template') }).click();
  const tools = page.getByRole('region', { name: tKey('members.template.tools'), exact: true });
  const mcp = tools.getByRole('button', { name: /^MCP/ });
  await expect(mcp).toContainText('ticket_lookup');
  await mcp.click();
  // Pop-up gộp theo connector: `ticket_lookup` khai `server_ref: env:…` (không thuộc mục danh mục) nằm ở "Connector khác".
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('button', { name: t('Connector khác') }).click();
  await expect(dialog.getByText('ticket_lookup', { exact: true })).toBeVisible();
  await expect(dialog).toContainText('Tra một ticket bàn dịch vụ theo mã');
});
