import { expect, t, tKey, tPattern, test } from './support/journey';
import { apiAs, approveFromConversation, loginAs, openConnections, startConversation, switchPersona } from './support/workspace';

/**
 * Spec 022 (`_sample_b`): kb-researcher đề xuất effect `update_ticket_status` (tool MCP ghi, tier W) → phiếu duyệt
 * hiện connector, tool, mức rủi ro và đúng đối số → duyệt → platform gọi tool một lần (fixture MCP server, dữ liệu
 * tổng hợp) → agent nhận kết quả và trả lời. Trang Kết nối hiện mục cho ghi và giới hạn đang áp.
 * Model scripted: tests/e2e/model-scripts/mcp-write-sample-b.json.
 */
// Hành trình J4 của plan production: thao tác ghi chờ duyệt, được duyệt, chạy đúng một lần và được ghi lại.
test('tool ghi chạy qua effect sau khi con người duyệt đúng payload', { tag: '@goal:J4' }, async ({ page }) => {
  await loginAs(page, 'user-b-desk-head');
  await startConversation(page, 'Đóng ticket TCK-1002 trên bàn dịch vụ (WRITE-E2E).', 'kb-researcher');

  const dialog = await approveFromConversation(page);
  await expect(dialog.getByTestId('approval-kind')).toHaveText(t('Việc có tác động'));
  await expect(dialog).toContainText('Đóng ticket TCK-1002 (E2E)');
  await expect(dialog).not.toContainText(t('Đề xuất chuyển cho'));
  const tool = dialog.getByRole('region', { name: t('Gọi tool ghi ra hệ thống ngoài') });
  await expect(tool.getByTestId('tool-effect-tier')).toHaveText('W');
  await expect(tool).toContainText('servicedesk');
  await expect(tool).toContainText('update_desk_ticket');
  await expect(tool).toContainText('update_ticket_status');
  const args = tool.getByRole('table', { name: t('Đối số sẽ gửi') });
  await expect(args).toContainText('"TCK-1002"');
  await expect(args).toContainText('"closed"');
  // Người duyệt không thấy địa chỉ máy chủ connector (địa chỉ nội bộ chỉ hiện ở trang quản trị).
  await expect(tool.getByText(t('Máy chủ'), { exact: true })).toHaveCount(0);
  await expect(tool).not.toContainText('127.0.0.1');
  await expect(dialog.getByTestId('approval-status')).toHaveText(tKey('labels.proposalStatus.pending'));
  await page.screenshot({ path: test.info().outputPath('approval-card.png'), fullPage: true });

  await dialog.getByRole('radio', { name: new RegExp(`^${tKey('approval.choice.approve.label')}`) }).check();
  await dialog.getByRole('button', { name: t('Duyệt và cho chạy') }).click();
  await expect(dialog.getByText(t('Trạng thái gọi tool'))).toBeVisible();
  await expect(dialog.getByText(t('Tool đã chạy xong'), { exact: true })).toBeVisible();
  await expect(dialog).toContainText(`${t('Lần gọi')}:`);
  // Thẻ trạng thái ở đầu phiếu cập nhật ngay sau quyết định.
  await expect(dialog.getByTestId('approval-status')).toHaveText(tKey('labels.proposalStatus.approved'));
  await page.screenshot({ path: test.info().outputPath('approval-approved.png'), fullPage: true });
  await dialog.getByRole('button', { name: t('Đóng') }).first().click();
  await expect(dialog).toBeHidden();

  // Agent nhận kết quả tool và trả lời trong hội thoại.
  await expect(page.getByRole('article', { name: t('Tin nhắn từ {{name}}', { name: 'Tra cứu sổ tay dịch vụ' }) })
    .filter({ hasText: 'Đã đổi trạng thái ticket TCK-1002 sang closed qua tool ghi (E2E).' })).toBeVisible();

  // Audit `tool_call` của lời gọi ghi (dashboard quản trị): một lần, allow/ok; tool W kèm giới hạn đang áp.
  const admin = await apiAs('user-b-admin');
  const connectors = await (await admin.get('admin/connectors')).json();
  const writes = connectors.recent_calls.filter((call: { tool_id: string }) => call.tool_id === 'update_desk_ticket');
  expect(writes.map((call: { decision: string; result: string }) => [call.decision, call.result])).toEqual([['allow', 'ok']]);
  const writeTool = connectors.tools.find((item: { tool_id: string }) => item.tool_id === 'update_desk_ticket');
  expect(writeTool).toMatchObject({ risk_tier: 'W', allow_write: true, bound_agents: ['kb-researcher'] });
  expect(writeTool.limits).toMatchObject({ max_output_chars: 20000, custom: ['max_output_chars'] });

  // Mục Kết nối (Cài đặt), chi tiết servicedesk: cho ghi, tool ghi đi qua effect, giới hạn riêng của connector.
  await switchPersona(page, 'user-b-admin', 'Quản trị org mẫu B');
  await openConnections(page);
  await page.getByRole('region', { name: 'Bàn dịch vụ (fixture)' })
    .getByRole('button', { name: t('Xem chi tiết {{name}}', { name: 'Bàn dịch vụ (fixture)' }) }).click();
  const desk = page.getByRole('dialog', { name: 'Bàn dịch vụ (fixture)', exact: true });
  await expect(desk).toContainText(t('Cho phép tool ghi'));
  await expect(desk).toContainText(t('qua effect {{effects}} (cần duyệt trước mỗi lần ghi)', { effects: 'update_ticket_status' }));
  await expect(desk.getByTestId('connector-limits')).toContainText(
    tPattern('Giới hạn: {{chars}} ký tự kết quả · {{bytes}} byte response · timeout {{seconds}} giây', { chars: 20000 }));
});
