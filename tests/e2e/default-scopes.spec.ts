import { randomUUID } from 'node:crypto';
import { expect, test, type APIRequestContext, type Page } from '@playwright/test';
import { apiAs } from './support/workspace';

/**
 * Spec 047: Template khai phạm vi mặc định cho connector (`default_scopes`); agent không tự khai phạm vi dùng mặc định thay
 * vì bị chặn `scope_required`. Admin bật tool Drive của org (server Google chế độ fake), gắn cho kb-researcher
 * (không có phạm vi riêng), đặt mặc định qua màn Template (API) → người giám sát mở hồ sơ agent › Cấu hình (chỉ xem; sửa
 * cần `agent.configure`, có ở `AgentConfigPanel.test.tsx` và test DB): "Đang dùng phạm vi mặc định của Template"; phạm vi
 * riêng thay mặc định; bỏ phạm vi riêng thì quay về mặc định. Dọn lại mặc định và tool ở cuối.
 */
const ADMIN = 'user-b-admin';
// Người giám sát kb-researcher: xem cấu hình agent ở hồ sơ agent (trang Thành viên); admin không có trang này.
const SUPERVISOR = 'user-b-desk-deputy';
const CONNECTOR = 'google-workspace';
const TOOL = 'drive_search';
const AGENT_ID = 'kb-researcher';
const AGENT = 'Tra cứu sổ tay dịch vụ';
const FOLDER = 'fake-folder-gsm-tinh-trang-xe';

async function loginAs(page: Page, principalId: string): Promise<void> {
  await page.goto('/');
  await page.getByRole('button', { name: 'Chọn người dùng mẫu' }).click();
  await page.locator(`[role="option"][data-value="${principalId}"]`).click();
  await page.getByRole('button', { name: 'Vào bằng người mẫu' }).click();
  await expect(page.getByRole('button', { name: /^Tài khoản:/ })).toBeVisible();
}

/** Bật `drive_search` của connector Google của org; org chưa kết nối tài khoản thì đăng nhập ở màn đồng ý giả của server
 * Google chế độ fake (không gọi Google), như thẻ Kết nối. Connector đã bật (spec chạy trước) thì giữ nguyên. */
async function enableDriveSearch(page: Page, admin: APIRequestContext): Promise<void> {
  const mine = (await (await admin.get('connectors')).json()).items.find((item: { connector_id: string }) =>
    item.connector_id === CONNECTOR);
  if (mine?.enabled) return;
  const enable = async () => {
    const preview = await (await admin.get(`connectors/${CONNECTOR}/tools`)).json();
    return admin.post(`connectors/${CONNECTOR}/enable`, { headers: { 'Idempotency-Key': randomUUID() }, data: {
      expected_template_version: preview.template_version, manifest_digest: preview.manifest_digest, tools: [TOOL] } });
  };
  let enabled = await enable();
  if (enabled.status() === 409 && (await enabled.json()).code === 'connector_account_not_connected') {
    const link = await admin.post(`connectors/${CONNECTOR}/account-link`, { headers: { 'Idempotency-Key': randomUUID() } });
    expect(link.ok(), await link.text()).toBe(true);
    await page.goto((await link.json()).authorization_url);
    await page.getByRole('link', { name: /^Cho phép bằng / }).first().click();
    await page.waitForURL(/\/(settings\/connectors|connections)/);
    enabled = await enable();
  }
  expect(enabled.status(), await enabled.text()).toBe(200);
}

/** Gắn hoặc gỡ tool của kb-researcher, giữ nguyên phần còn lại của cấu hình; trả về có đổi hay không. */
async function setAgentTool(admin: APIRequestContext, attach: boolean): Promise<boolean> {
  const config = await (await admin.get(`agents/${AGENT_ID}/configuration`)).json();
  if (config.tool_ids.includes(TOOL) === attach) return false;
  const tools = attach ? [...config.tool_ids, TOOL] : config.tool_ids.filter((id: string) => id !== TOOL);
  const revision = await admin.post(`agents/${AGENT_ID}/configuration-revisions`, {
    headers: { 'Idempotency-Key': randomUUID() }, data: {
      name: config.name, description: config.description, role: config.role, instructions: config.instructions,
      model_ref: config.model_ref, skill_ids: config.skill_ids, delegate_agent_ids: config.delegate_agent_ids,
      expected_version: config.version, tool_ids: tools, connector_scopes: {} } });
  expect(revision.ok(), await revision.text()).toBe(true);
  return true;
}

async function setDefaultScopes(admin: APIRequestContext, scopes: Record<string, unknown>): Promise<void> {
  const current = await (await admin.get('admin/template-config')).json();
  const saved = await admin.put('admin/template-config', { headers: { 'Idempotency-Key': randomUUID() }, data: {
    expected_template_version: current.template_version, default_scopes: scopes, note: 'E2E Spec 047' } });
  expect(saved.ok(), await saved.text()).toBe(true);
}

async function openConfig(page: Page) {
  await page.goto('/members');
  await page.getByRole('complementary', { name: 'Danh bạ' }).getByRole('button', { name: new RegExp(`^${AGENT}`) }).click();
  const profile = page.getByRole('article', { name: AGENT });
  await profile.getByRole('tab', { name: 'Cấu hình', exact: true }).click();
  const form = profile.getByRole('form', { name: 'Sửa cấu hình agent' });
  await expect(form).toBeVisible();
  return form;
}

/** Lưu phạm vi của kb-researcher như màn cấu hình (người có `agent.configure`): `{}` = dùng mặc định của Template. */
async function saveAgentScopes(admin: APIRequestContext, scopes: Record<string, unknown>): Promise<void> {
  const config = await (await admin.get(`agents/${AGENT_ID}/configuration`)).json();
  const revision = await admin.post(`agents/${AGENT_ID}/configuration-revisions`, {
    headers: { 'Idempotency-Key': randomUUID() }, data: {
      name: config.name, description: config.description, role: config.role, instructions: config.instructions,
      model_ref: config.model_ref, skill_ids: config.skill_ids, delegate_agent_ids: config.delegate_agent_ids,
      tool_ids: config.tool_ids, expected_version: config.version, connector_scopes: scopes } });
  expect(revision.ok(), await revision.text()).toBe(true);
}

test('phạm vi mặc định của Template: agent không tự khai dùng mặc định; hồ sơ agent cho thấy mặc định hay phạm vi riêng', {
  tag: ['@goal:H2'],
}, async ({ page }) => {
  const admin = await apiAs(ADMIN);
  await enableDriveSearch(page, admin);
  const attached = await setAgentTool(admin, true);
  await setDefaultScopes(admin, { [CONNECTOR]: { read: [FOLDER], write: [] } });
  try {
    // API: agent chưa có phạm vi riêng → đang dùng mặc định; đọc/ghi chọn được gồm tham chiếu mặc định.
    const config = await (await admin.get(`agents/${AGENT_ID}/configuration`)).json();
    expect(config.connector_scopes).toEqual({});
    expect(config.scope_options).toMatchObject([{ connector_id: CONNECTOR, kind: 'folders', uses_default: true,
      default: { read: [FOLDER], write: [] }, read_refs: [FOLDER] }]);

    // Người giám sát mở hồ sơ agent › Cấu hình (chỉ xem): mục phạm vi nói rõ agent đang dùng mặc định của Template.
    await loginAs(page, SUPERVISOR);
    const form = await openConfig(page);
    const scopes = form.getByRole('region', { name: 'Phạm vi tài nguyên' });
    await expect(scopes).toContainText('Đang dùng phạm vi mặc định của Template');
    await expect(scopes).not.toContainText('Sửa ở đây'); // người chỉ xem không được gợi ý sửa
    await expect(scopes.getByRole('list', { name: 'Đọc (folders) đã chọn' })).toContainText(FOLDER);
    await scopes.scrollIntoViewIfNeeded();
    await page.screenshot({ path: test.info().outputPath('01-uses-default.png') });

    // Phạm vi riêng (không đọc gì) thay mặc định; người chỉ xem không thấy nút Dùng mặc định.
    await saveAgentScopes(admin, { [CONNECTOR]: { read: [], write: [] } });
    await page.reload();
    const own = (await openConfig(page)).getByRole('region', { name: 'Phạm vi tài nguyên' });
    await expect(own).toContainText('Agent có phạm vi riêng');
    await expect(own.getByRole('list', { name: 'Đọc (folders) đã chọn' })).toHaveCount(0);
    await expect(own.getByRole('button', { name: /^Dùng phạm vi mặc định/ })).toHaveCount(0);
    await own.scrollIntoViewIfNeeded();
    await page.screenshot({ path: test.info().outputPath('02-own-scope.png') });

    // Bỏ phạm vi riêng (lệnh lưu không có connector) → quay về mặc định.
    await saveAgentScopes(admin, {});
    await page.reload();
    const back = (await openConfig(page)).getByRole('region', { name: 'Phạm vi tài nguyên' });
    await expect(back).toContainText('Đang dùng phạm vi mặc định của Template');

    // Màn điện thoại, giao diện tối: mục phạm vi không tràn ngang.
    await page.setViewportSize({ width: 390, height: 844 });
    await page.emulateMedia({ colorScheme: 'dark' });
    await back.scrollIntoViewIfNeeded();
    const box = await back.boundingBox();
    expect(box && box.x + box.width).toBeLessThanOrEqual(390);
    await page.screenshot({ path: test.info().outputPath('03-phone-dark.png') });
  } finally {
    await setDefaultScopes(admin, {});
    if (attached) await setAgentTool(admin, false);
  }
});
