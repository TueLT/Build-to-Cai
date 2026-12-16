import { randomUUID } from 'node:crypto';
import { expect, test, type APIRequestContext, type Page } from '@playwright/test';
import { apiAs, setAccountMode } from './support/workspace';

/**
 * Spec 164 (north star AG-13): agent cần dùng tài khoản riêng của người hỏi mà người đó chưa cho phép → cAI không gọi
 * server, thẻ "Cho phép" ngay dưới câu trả lời → Chỉ lần này + "Kết nối và cho phép" (chưa có tài khoản: đăng nhập ở cửa
 * sổ con, màn đồng ý giả của server Google chế độ fake, không gọi Google) → "Đã cho phép" → "Làm tiếp" → lượt mới chạy tool
 * bằng tài khoản của người đó. Tải lại trang: thẻ đã trả lời không vẽ lại. Cài đặt › Kết nối: "Agent được dùng tài khoản
 * của bạn" và Thu hồi. Model scripted: tests/e2e/model-scripts/consent-card.json (lượt "làm tiếp" dùng connect-card.json).
 */
const ADMIN = 'user-b-admin';
const REQUESTER = 'user-b-desk-deputy';
// Spec 175: Google ở chế độ Của từng người, tool tên thường dùng tài khoản của người hỏi.
const PERSONAL = 'google-workspace';
const TRIAGE = 'Dẫn nhóm phân loại sự cố';
const AGENT = 'Tra cứu sổ tay dịch vụ';
const CONNECTOR = 'Google Workspace';

async function loginAs(page: Page, principalId: string): Promise<void> {
  await page.goto('/');
  await page.getByRole('button', { name: 'Chọn người dùng mẫu' }).click();
  await page.locator(`[role="option"][data-value="${principalId}"]`).click();
  await page.getByRole('button', { name: 'Vào bằng người mẫu' }).click();
  await expect(page.getByRole('button', { name: /^Tài khoản:/ })).toBeVisible();
}

async function startConversation(page: Page, text: string): Promise<void> {
  await page.getByRole('region', { name: 'Agent & cuộc trò chuyện' }).getByRole('button', { name: TRIAGE, exact: true }).click();
  await page.getByRole('button', { name: 'Cuộc trò chuyện mới' }).first().click();
  const composer = page.getByRole('combobox', { name: 'Nhập yêu cầu gửi cho agent…' });
  await composer.fill(text);
  await composer.press('Enter');
  await expect(page).toHaveURL(/\/conversations\/(?!new)[^/]+$/);
}

/** Admin bật tool tìm Drive và gắn cho kb-researcher (bỏ qua phần đã có: connect-card.spec.ts cũng làm). */
async function attachPersonalSearch(admin: APIRequestContext): Promise<void> {
  const mine = (await (await admin.get('connectors')).json()).items.find((item: { connector_id: string }) =>
    item.connector_id === PERSONAL);
  if (!mine?.tools.some((tool: { tool_id: string }) => tool.tool_id === 'drive_search')) {
    const preview = await (await admin.get(`connectors/${PERSONAL}/tools`)).json();
    const enabled = await admin.post(`connectors/${PERSONAL}/enable`, { headers: { 'Idempotency-Key': randomUUID() }, data: {
      expected_template_version: preview.template_version, manifest_digest: preview.manifest_digest,
      tools: ['drive_search'] } });
    expect(enabled.status(), await enabled.text()).toBe(200);
  }
  const config = await (await admin.get('agents/kb-researcher/configuration')).json();
  if (config.tool_ids.includes('drive_search')) return;
  const revision = await admin.post('agents/kb-researcher/configuration-revisions', {
    headers: { 'Idempotency-Key': randomUUID() }, data: {
      name: config.name, description: config.description, role: config.role, instructions: config.instructions,
      model_ref: config.model_ref, skill_ids: config.skill_ids, delegate_agent_ids: config.delegate_agent_ids,
      expected_version: config.version, tool_ids: [...config.tool_ids, 'drive_search'] } });
  expect(revision.ok(), await revision.text()).toBe(true);
}

test('thẻ Cho phép: Chỉ lần này + Kết nối và cho phép → Làm tiếp chạy tool; Cài đặt thu hồi', {
  tag: ['@goal:H2', '@ns:AG-13'],
}, async ({ page }) => {
  await setAccountMode(ADMIN, PERSONAL, 'personal');
  await attachPersonalSearch(await apiAs(ADMIN));
  const requester = await apiAs(REQUESTER);
  // Test này đi nhánh "chưa có tài khoản": spec khác (connections-picker) có thể đã liên kết tài khoản riêng của cùng người
  // mẫu trên DB E2E dùng lại, nên ngắt trước (chưa liên kết thì API trả lỗi, bỏ qua).
  await requester.delete(`connectors/my/${PERSONAL}/account`);

  await loginAs(page, REQUESTER);
  await startConversation(page, 'Tìm quy trình máy in trong Drive của tôi (CONSENT-E2E).');
  const answer = page.getByRole('article', { name: `Tin nhắn từ ${TRIAGE}` })
    .filter({ hasText: 'cần bạn cho phép trợ lý tra cứu' });
  const card = answer.getByRole('region', { name: `Cho phép ${AGENT} dùng tài khoản ${CONNECTOR} của bạn?` });
  await expect(card).toBeVisible();
  await expect(card).toContainText('Việc ghi vẫn chờ bạn duyệt');
  await expect(card.getByRole('radio', { name: /^Chỉ lần này/ })).toBeChecked();
  await expect(answer.getByTestId('connect-card')).toHaveCount(0); // chưa cho phép thì chưa hỏi tới kết nối
  await page.screenshot({ path: test.info().outputPath('01-consent-card.png') });

  // Chưa có tài khoản: ghi đồng ý rồi đăng nhập ở cửa sổ con; trang Kết nối trong cửa sổ đó gửi kết quả về rồi tự đóng.
  const [popup] = await Promise.all([page.waitForEvent('popup'),
    card.getByRole('button', { name: 'Kết nối và cho phép' }).click()]);
  await popup.getByRole('link', { name: /^Cho phép bằng / }).first().click();
  await popup.waitForEvent('close');
  const allowed = answer.getByRole('region', { name: `Đã cho phép ${AGENT} dùng ${CONNECTOR}` });
  await expect(allowed).toContainText('Cho lượt nhắn tới của bạn trong hội thoại này.');
  await page.screenshot({ path: test.info().outputPath('02-allowed.png') });
  // Màn hình điện thoại, giao diện tối: thẻ không tràn ngang.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: 'dark' });
  await allowed.scrollIntoViewIfNeeded();
  const box = await allowed.boundingBox();
  expect(box && box.x + box.width).toBeLessThanOrEqual(390);
  await page.screenshot({ path: test.info().outputPath('03-phone-dark.png') });
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.emulateMedia({ colorScheme: 'light' });

  // Làm tiếp: lượt mới của chính người đó dùng đồng ý một lần, gọi tool bằng tài khoản vừa kết nối.
  await allowed.getByRole('button', { name: 'Làm tiếp' }).click();
  const conclusion = page.getByRole('article', { name: `Tin nhắn từ ${TRIAGE}` })
    .filter({ hasText: 'Đã tìm trong Google Drive của bạn' });
  await expect(conclusion).toBeVisible({ timeout: 60_000 });
  await expect(conclusion.getByTestId('consent-card')).toHaveCount(0);

  // API: lượt đầu bị chặn vì thiếu đồng ý (không gọi server), lượt sau chạy được; đồng ý một lần đã dùng.
  const conversationId = new URL(page.url()).pathname.split('/').pop();
  const requests = (await (await requester.get(`conversations/${conversationId}/requests`)).json()).items
    .sort((a: { enqueue_sequence: number }, b: { enqueue_sequence: number }) => a.enqueue_sequence - b.enqueue_sequence);
  const toolSteps = async (runId: string) => ((await (await requester.get(`runs/${runId}/activity`)).json()).items as
    { kind: string; tool_id: string; status: string; connection_needed: unknown }[])
    .filter((item) => item.kind === 'tool_call' && item.tool_id === 'drive_search');
  expect(requests).toHaveLength(2);
  expect(await toolSteps(requests[0].run_id)).toMatchObject([{ status: 'error', connection_needed: {
    connector_id: PERSONAL, account: 'user', reason: 'consent', agent_id: 'kb-researcher', agent_name: AGENT } }]);
  expect(await toolSteps(requests[1].run_id)).toMatchObject([{ status: 'ok', connection_needed: null }]);
  const listed = await (await requester.get('connectors/my/consents', { params: { conversation_id: conversationId! } })).json();
  expect(listed.items).toEqual([]);
  expect(listed.once).toMatchObject([{ agent_id: 'kb-researcher', scope: 'once', used: true }]);

  // Tải lại: thẻ đã trả lời (đồng ý một lần tạo sau lời gọi bị chặn) không vẽ lại.
  await page.reload();
  await expect(conclusion).toBeVisible();
  await expect(page.getByTestId('consent-card')).toHaveCount(0);

  // Cài đặt › Kết nối: "Luôn cho phép mọi agent" (API như thẻ) hiện ở danh sách; Thu hồi tất cả để agent hỏi lại.
  const always = await requester.post(`connectors/my/${PERSONAL}/consents`, {
    headers: { 'Idempotency-Key': randomUUID() }, data: { agent_id: null, scope: 'always' } });
  expect(always.status(), await always.text()).toBe(201);
  await page.goto('/settings/connectors');
  const section = page.getByRole('region', { name: 'Agent được dùng tài khoản của bạn' });
  const group = section.getByRole('list', { name: CONNECTOR });
  await expect(group).toContainText('Mọi agent');
  await section.scrollIntoViewIfNeeded();
  await page.screenshot({ path: test.info().outputPath('04-settings.png'), fullPage: true });
  await section.getByRole('button', { name: 'Thu hồi tất cả' }).click();
  await expect(section).toContainText('Chưa có agent nào được luôn cho phép.');
  expect((await (await requester.get('connectors/my/consents')).json()).items).toEqual([]);
});
