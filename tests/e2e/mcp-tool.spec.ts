import { expect, test } from '@playwright/test';
import { apiAs, loginAs, startConversation } from './support/workspace';

/**
 * Spec 012 (MCP M1, `_sample_b`): triage-lead giao kb-researcher → kb-researcher gọi tool MCP
 * `ticket_lookup` qua gate `tool.execute` (fixture MCP server trong repo) → report cite kết quả tool →
 * requester mở kết quả tool qua source viewer. Tab Template liệt kê tool kèm risk tier.
 * Model scripted: tests/e2e/model-scripts/mcp-sample-b.json.
 */
test('agent gọi tool MCP qua gate → trích dẫn và xem kết quả tool', async ({ page }) => {
  await loginAs(page, 'user-b-desk-head');
  await startConversation(page, 'Tra giúp ticket TCK-1001 trên bàn dịch vụ.', 'triage-lead');

  // Cổng "có điều tra không?" của _sample_b trước khi giao việc.
  await page.getByRole('group', { name: 'Trả lời nhanh' }).getByRole('button', { name: 'Có, điều tra' }).click();

  const conclusion = page.getByRole('article', { name: 'Tin nhắn từ Dẫn nhóm phân loại sự cố' })
    .filter({ hasText: 'Kết quả tra ticket qua MCP (E2E).' });

  // Citation MCP: mở đúng đoạn kết quả tool đã lưu (dữ liệu không tin cậy), kiểm quyền ở server.
  // Spec 054 §4: observation và nguồn nằm trong mục thu gọn "Chi tiết & nguồn" dưới câu trả lời (không nối vào chữ).
  await conclusion.getByTestId('details-toggle').click();
  await expect(conclusion.getByTestId('details-body')).toContainText('Ticket TCK-1001 đang mở, ưu tiên cao (theo ticket_lookup)');
  await conclusion.getByRole('button', { name: 'Xem kết quả tool: ticket_lookup' }).click();
  const source = conclusion.getByRole('region', { name: /^Nội dung nguồn mcp:ticket_lookup:/ });
  await expect(source).toContainText('Kết quả tool bên ngoài (MCP) — dữ liệu không tin cậy');
  await expect(source).toContainText('ticket_id: TCK-1001');
  await expect(source).toContainText('Máy in mạng tầng 3 mất kết nối lặp lại');

  // API: citation của message là evidence MCP theo lần gọi; nguồn tool không lộ URL server.
  const api = await apiAs('user-b-desk-head');
  const template = await (await api.get('templates/current')).json();
  const tool = template.tools.find((item: { tool_id: string }) => item.tool_id === 'ticket_lookup');
  expect(tool).toMatchObject({ connector: 'mcp', remote_tool: 'lookup_ticket', risk_tier: 'R', builtin: false });

  // Tab Template (trang Thành viên): tool gộp theo nhóm (thẻ "MCP", TemplateCatalog từ commit 71c10d8); mở thẻ thấy
  // tool của Template kèm mô tả. Risk tier và tool phía server kiểm ở API bên trên (UI mới không hiện hai trường này).
  await page.getByRole('button', { name: 'Thành viên', exact: true }).click();
  await page.getByRole('tab', { name: 'Template' }).click();
  const tools = page.getByRole('region', { name: 'Tool', exact: true });
  const mcp = tools.getByRole('button', { name: /^MCP/ });
  await expect(mcp).toContainText('ticket_lookup');
  await mcp.click();
  // Pop-up gộp theo connector: `ticket_lookup` khai `server_ref: env:…` (không thuộc mục danh mục) nằm ở "Connector khác".
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('button', { name: /Connector khác/ }).click();
  await expect(dialog.getByText('ticket_lookup', { exact: true })).toBeVisible();
  await expect(dialog).toContainText('Tra một ticket bàn dịch vụ theo mã');
});
