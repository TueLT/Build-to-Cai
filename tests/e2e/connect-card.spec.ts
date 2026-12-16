import { randomUUID } from 'node:crypto';
import { expect, t, test, tKey, tPattern } from './support/journey';
import { apiAs, loginAs, setAccountMode, startConversation } from './support/workspace';

/**
 * Spec 137 (north star AP-4, hành trình J2): agent cần tài khoản riêng của người yêu cầu mà người đó chưa kết nối → thẻ
 * "Kết nối" ngay dưới câu trả lời → bấm, đăng nhập ở cửa sổ con (màn đồng ý giả của server Google chế độ fake, không gọi
 * Google) → cửa sổ con tự đóng, thẻ thành "Đã kết nối" → "Làm tiếp" → lượt mới chạy tool bằng tài khoản vừa kết nối và
 * cite kết quả. Model scripted: tests/e2e/model-scripts/connect-card.json.
 */
const ADMIN = 'user-b-admin';
const REQUESTER = 'user-b-desk-head';
// Spec 175: Google ở chế độ Của từng người (mặc định của danh mục E2E), tool tên thường dùng tài khoản của người hỏi.
const PERSONAL = 'google-workspace';
/** Tên connector lấy từ danh mục connector của deployment (dữ liệu, không dịch). */
const PERSONAL_NAME = 'Google Workspace';
const TRIAGE = 'Dẫn nhóm phân loại sự cố';

test('thẻ Kết nối dưới câu trả lời → đăng nhập ở cửa sổ con → Làm tiếp chạy được tool', {
  tag: ['@goal:J2', '@goal:H2', '@ns:AP-4'],
}, async ({ page }) => {
  // Chuẩn bị (API): Google ở chế độ Của từng người; admin bật tool tìm Drive (spec trước chưa bật) và gắn cho kb-researcher;
  // người yêu cầu chưa kết nối tài khoản.
  await setAccountMode(ADMIN, PERSONAL, 'personal');
  const admin = await apiAs(ADMIN);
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
  if (!config.tool_ids.includes('drive_search')) {
    const revision = await admin.post('agents/kb-researcher/configuration-revisions', {
      headers: { 'Idempotency-Key': randomUUID() }, data: {
      name: config.name, description: config.description, role: config.role, instructions: config.instructions,
      model_ref: config.model_ref, skill_ids: config.skill_ids, delegate_agent_ids: config.delegate_agent_ids,
      expected_version: config.version, tool_ids: [...config.tool_ids, 'drive_search'] } });
    expect(revision.ok(), await revision.text()).toBe(true);
  }
  // Spec 164: người yêu cầu đã luôn cho kb-researcher dùng tài khoản riêng (thẻ "Cho phép" ở consent-card.spec.ts);
  // thu hồi ở cuối để không lọt sang spec khác.
  const requester = await apiAs(REQUESTER);
  const consent = await requester.post(`connectors/my/${PERSONAL}/consents`, {
    headers: { 'Idempotency-Key': randomUUID() }, data: { agent_id: 'kb-researcher', scope: 'always' } });
  expect(consent.status(), await consent.text()).toBe(201);

  await loginAs(page, REQUESTER);
  await startConversation(page, 'Tìm quy trình máy in trong Drive của tôi (CONNECT-E2E).', 'triage-lead');
  const answer = page.getByRole('article', { name: t('Tin nhắn từ {{name}}', { name: TRIAGE }) })
    .filter({ hasText: 'cần kết nối Google Drive của bạn trước' });
  const card = answer.getByRole('region', { name: t('Cần kết nối {{name}} để làm tiếp', { name: PERSONAL_NAME }) });
  // Run gốc chờ run con gọi connector; trên máy merge gate đang chạy hai stack, phản hồi có thể vượt expect mặc định 20 giây.
  await expect(card).toBeVisible({ timeout: 60_000 });
  await expect(card).toContainText(t('Agent dùng tài khoản {{name}} của chính bạn cho việc này; người khác không dùng được tài khoản của bạn.', { name: PERSONAL_NAME }));
  await page.screenshot({ path: test.info().outputPath('01-connect-card.png') });
  // Màn hình điện thoại, giao diện tối: thẻ không tràn ngang. Kiểm thẻ lúc còn nút Kết nối (dựng từ hoạt động của lượt):
  // "Đã kết nối" chỉ hiện ở chính thẻ vừa bấm (trạng thái trong component), thẻ vẽ lại sau lượt tiếp theo thì không còn,
  // nên chờ nó ở cuối test làm test treo tới hết 120 giây.
  const viewport = page.viewportSize();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: 'dark' });
  await card.scrollIntoViewIfNeeded();
  const box = await card.boundingBox();
  expect(box && box.x + box.width).toBeLessThanOrEqual(390);
  await page.screenshot({ path: test.info().outputPath('02-phone-dark.png') });
  if (viewport) await page.setViewportSize(viewport);
  await page.emulateMedia({ colorScheme: 'light' });

  // Đăng nhập ở cửa sổ con; trang Kết nối trong cửa sổ đó gửi kết quả về rồi tự đóng.
  const [popup] = await Promise.all([page.waitForEvent('popup'), card.getByRole('button', { name: tKey('connections.card.connect') }).click()]);
  await expect(card).toContainText(t('Đang chờ bạn đăng nhập ở cửa sổ mới…'));
  // Màn đồng ý giả của connector kit (Spec 131, trang của server, chỉ tiếng Việt): chọn tài khoản demo, đủ quyền.
  await popup.getByRole('link', { name: /^Cho phép bằng / }).first().click();
  await popup.waitForEvent('close');
  const connected = answer.getByRole('region', { name: t('Đã kết nối {{name}}', { name: PERSONAL_NAME }) });
  await expect(connected).toContainText(tPattern('Agent dùng {{label}} từ lần nhắn tới.'));
  await page.screenshot({ path: test.info().outputPath('03-connected.png') });

  // Làm tiếp: tin mới gửi agent; lượt mới gọi tool bằng tài khoản vừa kết nối và cite kết quả.
  await connected.getByRole('button', { name: t('Làm tiếp') }).click();
  await expect(page.getByText(t('Mình đã kết nối {{name}}, làm tiếp việc vừa rồi nhé.', { name: PERSONAL_NAME }))).toBeVisible();
  const conclusion = page.getByRole('article', { name: t('Tin nhắn từ {{name}}', { name: TRIAGE }) })
    .filter({ hasText: 'Đã tìm trong Google Drive của bạn (CONNECT-E2E)' });
  await expect(conclusion).toBeVisible({ timeout: 60_000 });
  // Lượt mới không cần kết nối nữa: không có thẻ; thẻ của lượt cũ giữ "Đã kết nối" (không còn nút Kết nối).
  await expect(conclusion.getByTestId('connect-card')).toHaveCount(0);
  await expect(page.getByRole('button', { name: tKey('connections.card.connect'), exact: true })).toHaveCount(0);

  // API: lượt đầu có `connection_needed` ở dòng hoạt động của lời gọi; lượt sau gọi tool thành công, không còn cần kết nối.
  const conversationId = new URL(page.url()).pathname.split('/').pop();
  const requests = (await (await requester.get(`conversations/${conversationId}/requests`)).json()).items
    .sort((a: { enqueue_sequence: number }, b: { enqueue_sequence: number }) => a.enqueue_sequence - b.enqueue_sequence);
  const toolSteps = async (runId: string) => ((await (await requester.get(`runs/${runId}/activity`)).json()).items as
    { kind: string; tool_id: string; status: string; connection_needed: unknown }[])
    .filter((item) => item.kind === 'tool_call' && item.tool_id === 'drive_search');
  expect(requests).toHaveLength(2);
  expect(await toolSteps(requests[0].run_id)).toMatchObject([{ status: 'error', connection_needed: {
    connector_id: PERSONAL, account: 'user', reason: 'not_connected' } }]);
  expect(await toolSteps(requests[1].run_id)).toMatchObject([{ status: 'ok', connection_needed: null }]);
  await page.screenshot({ path: test.info().outputPath('04-continued.png'), fullPage: true });
  expect((await requester.delete('connectors/my/consents')).status()).toBe(200);
});
