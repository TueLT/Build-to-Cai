import { randomUUID } from 'node:crypto';
import { expect, test, type Page } from '@playwright/test';
import { apiAs } from './support/workspace';

/**
 * Spec 137 (north star AP-4, hành trình J2): agent cần tài khoản riêng của người yêu cầu mà người đó chưa kết nối → thẻ
 * "Kết nối" ngay dưới câu trả lời → bấm, đăng nhập ở cửa sổ con (màn đồng ý giả của server Google chế độ fake, không gọi
 * Google) → cửa sổ con tự đóng, thẻ thành "Đã kết nối" → "Làm tiếp" → lượt mới chạy tool bằng tài khoản vừa kết nối và
 * cite kết quả. Model scripted: tests/e2e/model-scripts/connect-card.json.
 */
const ADMIN = 'user-b-admin';
const REQUESTER = 'user-b-desk-head';
const PERSONAL = 'google-personal';
const TRIAGE = 'Dẫn nhóm phân loại sự cố';

/** Đăng nhập bằng người mẫu; chờ menu tài khoản ở chân thanh bên (workspace đã mount). */
async function loginAs(page: Page, principalId: string): Promise<void> {
  await page.goto('/');
  await page.getByRole('button', { name: 'Chọn người dùng mẫu' }).click();
  await page.locator(`[role="option"][data-value="${principalId}"]`).click();
  await page.getByRole('button', { name: 'Vào bằng người mẫu' }).click();
  await expect(page.getByRole('button', { name: /^Tài khoản:/ })).toBeVisible();
}

/** Thanh bên: agent → cuộc trò chuyện mới → gửi tin đầu tiên. */
async function startConversation(page: Page, text: string): Promise<void> {
  await page.getByRole('region', { name: 'Agent & cuộc trò chuyện' }).getByRole('button', { name: TRIAGE, exact: true }).click();
  await page.getByRole('button', { name: 'Cuộc trò chuyện mới' }).first().click();
  const composer = page.getByRole('combobox', { name: 'Nhập yêu cầu gửi cho agent…' });
  await composer.fill(text);
  await composer.press('Enter');
  await expect(page).toHaveURL(/\/conversations\/(?!new)[^/]+$/);
}

test('thẻ Kết nối dưới câu trả lời → đăng nhập ở cửa sổ con → Làm tiếp chạy được tool', {
  tag: ['@goal:J2', '@goal:H2', '@ns:AP-4'],
}, async ({ page }) => {
  // Chuẩn bị (API): admin bật tool tìm Drive cá nhân và gắn cho kb-researcher; người yêu cầu chưa kết nối tài khoản.
  const admin = await apiAs(ADMIN);
  const preview = await (await admin.get(`connectors/${PERSONAL}/tools`)).json();
  const enabled = await admin.post(`connectors/${PERSONAL}/enable`, { headers: { 'Idempotency-Key': randomUUID() }, data: {
    expected_template_version: preview.template_version, manifest_digest: preview.manifest_digest,
    tools: ['personal_drive_search'] } });
  expect(enabled.status(), await enabled.text()).toBe(200);
  const config = await (await admin.get('agents/kb-researcher/configuration')).json();
  const revision = await admin.post('agents/kb-researcher/configuration-revisions', {
    headers: { 'Idempotency-Key': randomUUID() }, data: {
    name: config.name, description: config.description, role: config.role, instructions: config.instructions,
    model_ref: config.model_ref, skill_ids: config.skill_ids, delegate_agent_ids: config.delegate_agent_ids,
    expected_version: config.version, tool_ids: [...config.tool_ids, 'personal_drive_search'] } });
  expect(revision.ok(), await revision.text()).toBe(true);
  // Spec 164: người yêu cầu đã luôn cho kb-researcher dùng tài khoản riêng (thẻ "Cho phép" ở consent-card.spec.ts);
  // thu hồi ở cuối để không lọt sang spec khác.
  const requester = await apiAs(REQUESTER);
  const consent = await requester.post(`connectors/my/${PERSONAL}/consents`, {
    headers: { 'Idempotency-Key': randomUUID() }, data: { agent_id: 'kb-researcher', scope: 'always' } });
  expect(consent.status(), await consent.text()).toBe(201);

  await loginAs(page, REQUESTER);
  await startConversation(page, 'Tìm quy trình máy in trong Drive của tôi (CONNECT-E2E).');
  const answer = page.getByRole('article', { name: `Tin nhắn từ ${TRIAGE}` })
    .filter({ hasText: 'cần kết nối Google Drive của bạn trước' });
  const card = answer.getByRole('region', { name: 'Cần kết nối Google Workspace cá nhân để làm tiếp' });
  await expect(card).toBeVisible();
  await expect(card).toContainText('tài khoản Google Workspace cá nhân của chính bạn');
  await page.screenshot({ path: test.info().outputPath('01-connect-card.png') });

  // Đăng nhập ở cửa sổ con; trang Kết nối trong cửa sổ đó gửi kết quả về rồi tự đóng.
  const [popup] = await Promise.all([page.waitForEvent('popup'), card.getByRole('button', { name: 'Kết nối' }).click()]);
  await expect(card).toContainText('Đang chờ bạn đăng nhập ở cửa sổ mới…');
  // Màn đồng ý giả của connector kit (Spec 131): chọn tài khoản demo, đủ quyền.
  await popup.getByRole('link', { name: /^Cho phép bằng / }).first().click();
  await popup.waitForEvent('close');
  const connected = answer.getByRole('region', { name: 'Đã kết nối Google Workspace cá nhân' });
  await expect(connected).toContainText('Agent dùng');
  await page.screenshot({ path: test.info().outputPath('02-connected.png') });

  // Làm tiếp: tin mới gửi agent; lượt mới gọi tool bằng tài khoản vừa kết nối và cite kết quả.
  await connected.getByRole('button', { name: 'Làm tiếp' }).click();
  await expect(page.getByText('Mình đã kết nối Google Workspace cá nhân, làm tiếp việc vừa rồi nhé.')).toBeVisible();
  const conclusion = page.getByRole('article', { name: `Tin nhắn từ ${TRIAGE}` })
    .filter({ hasText: 'Đã tìm trong Google Drive của bạn (CONNECT-E2E)' });
  await expect(conclusion).toBeVisible();
  // Lượt mới không cần kết nối nữa: không có thẻ; thẻ của lượt cũ giữ "Đã kết nối" (không còn nút Kết nối).
  await expect(conclusion.getByTestId('connect-card')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Kết nối', exact: true })).toHaveCount(0);

  // API: lượt đầu có `connection_needed` ở dòng hoạt động của lời gọi; lượt sau gọi tool thành công, không còn cần kết nối.
  const conversationId = new URL(page.url()).pathname.split('/').pop();
  const requests = (await (await requester.get(`conversations/${conversationId}/requests`)).json()).items
    .sort((a: { enqueue_sequence: number }, b: { enqueue_sequence: number }) => a.enqueue_sequence - b.enqueue_sequence);
  const toolSteps = async (runId: string) => ((await (await requester.get(`runs/${runId}/activity`)).json()).items as
    { kind: string; tool_id: string; status: string; connection_needed: unknown }[])
    .filter((item) => item.kind === 'tool_call' && item.tool_id === 'personal_drive_search');
  expect(requests).toHaveLength(2);
  expect(await toolSteps(requests[0].run_id)).toMatchObject([{ status: 'error', connection_needed: {
    connector_id: PERSONAL, account: 'user', reason: 'not_connected' } }]);
  expect(await toolSteps(requests[1].run_id)).toMatchObject([{ status: 'ok', connection_needed: null }]);
  await page.screenshot({ path: test.info().outputPath('03-continued.png'), fullPage: true });
  // Màn hình điện thoại, giao diện tối: thẻ không tràn ngang.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: 'dark' });
  await connected.scrollIntoViewIfNeeded();
  const box = await connected.boundingBox();
  expect(box && box.x + box.width).toBeLessThanOrEqual(390);
  await page.screenshot({ path: test.info().outputPath('04-phone-dark.png') });
  expect((await requester.delete('connectors/my/consents')).status()).toBe(200);
});
