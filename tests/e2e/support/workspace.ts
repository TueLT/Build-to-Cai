import { expect, request, type APIRequestContext, type Locator, type Page } from '@playwright/test';
import { closeNav, isPhone, openNav, t, tKey, tPattern } from './journey';

/**
 * Thao tác chung cho E2E Spec 011 §5. Người mẫu lấy từ people file fixture backend/tests/fixtures/people/people.yaml; backend
 * E2E chạy CAI_ENV=test với model scripted (tests/e2e/model-scripts), xem docs/development.md.
 */

export const API_URL = `http://127.0.0.1:${process.env.CAI_E2E_API_PORT ?? '8000'}/api/v1`;

/**
 * Đăng nhập bằng người mẫu (chọn trong danh sách demo) và chờ workspace mount (nút tài khoản ở chân thanh bên; điện thoại:
 * thanh bên là drawer đang đóng nên chỉ chờ vùng nội dung và nút có trong trang). Chữ theo ngôn ngữ của project (journey.ts).
 */
export async function loginAs(page: Page, principalId: string): Promise<void> {
  await page.goto('/');
  await page.getByRole('button', { name: tKey('auth.demoAccount') }).click();
  await page.locator(`[role="option"][data-value="${principalId}"]`).click();
  await page.getByRole('button', { name: t('Vào bằng người mẫu') }).click();
  if (!isPhone(page)) {
    await expect(personaButton(page)).toBeVisible();
    return;
  }
  await expect(page.locator('main#main')).toBeVisible();
  await expect(page.locator(`aside.sidebar [aria-label^="${t('Tài khoản: {{name}}').split('{{')[0]}"]`)).toHaveCount(1);
}

/** Thẻ tài khoản ở chân sidebar ("Tài khoản: <tên>"): mở menu Cài đặt / Đăng xuất. Điện thoại: `openNav` trước. */
export function personaButton(page: Page): Locator {
  return page.getByRole('button', { name: tPattern('Tài khoản: {{name}}', {}, { start: true }) });
}

/** Đổi người mẫu: đăng xuất qua menu tài khoản rồi vào lại bằng người khác (menu không còn đổi danh tính tại chỗ). */
export async function switchPersona(page: Page, principalId: string, displayName: string): Promise<void> {
  await openNav(page);
  await personaButton(page).click();
  await page.getByRole('menuitem', { name: t('Đăng xuất') }).click();
  await expect(page).toHaveURL(/\/login/);
  await loginAs(page, principalId);
  await openNav(page);
  await expect(personaButton(page)).toContainText(displayName);
  await closeNav(page);
}

export function composer(page: Page): Locator {
  return page.getByRole('combobox', { name: t('Nhập yêu cầu gửi cho agent…') });
}

/**
 * Mở nhóm của agent trong sidebar (danh sách hoặc thẻ ghim) nếu đang đóng; trả về vùng hội thoại của agent đó. Điện
 * thoại: mở drawer trước.
 */
export async function openAgentThreads(page: Page, agentId: string): Promise<Locator> {
  await openNav(page);
  const row = sidebarAgent(page, agentId);
  if ((await row.getAttribute('aria-expanded')) !== 'true') await row.click();
  const threads = page.locator(`[data-agent-threads="${agentId}"]`);
  await expect(threads).toBeVisible();
  return threads;
}

/** "Cuộc trò chuyện mới" của agent trong sidebar: mở hội thoại trống với agent đó. */
export async function newConversation(page: Page, agentId: string): Promise<void> {
  const threads = await openAgentThreads(page, agentId);
  await threads.getByRole('button', { name: t('Cuộc trò chuyện mới'), exact: true }).click();
  await expect(composer(page)).toBeVisible();
}

/** Mở hội thoại mới với agent đích từ sidebar rồi gửi tin nhắn đầu tiên; trả về URL của hội thoại. */
export async function startConversation(page: Page, text: string, agentId: string): Promise<string> {
  await newConversation(page, agentId);
  await composer(page).fill(text);
  await composer(page).press('Enter');
  await expect(page).toHaveURL(/\/conversations\/(?!new)[^/]+$/);
  return page.url();
}

/** Mở yêu cầu duyệt từ khối hoạt động của hội thoại; trả về dialog "Yêu cầu duyệt". */
export async function approveFromConversation(page: Page): Promise<Locator> {
  await page.getByRole('button', { name: t('Mở yêu cầu duyệt'), exact: true }).click();
  const dialog = approvalDialog(page);
  await expect(dialog.getByTestId('approval-kind')).toBeVisible();
  return dialog;
}

export function approvalDialog(page: Page): Locator {
  return page.getByRole('dialog', { name: tKey('approval.panel.title') });
}

export async function submitApproval(dialog: Locator): Promise<void> {
  await dialog.getByRole('radio', { name: new RegExp(`^${tKey('approval.choice.approve.label')}`) }).check();
  await dialog.getByRole('button', { name: t('Duyệt và cho chạy') }).click();
  await expect(dialog.getByText(t('Đã chuyển việc'), { exact: true })).toBeVisible();
  await dialog.getByRole('button', { name: t('Đóng') }).first().click();
  await expect(dialog).toBeHidden();
}

/** Vùng thông báo đẩy (toast) góc trên phải: vùng live `polite`, toast lỗi dùng role="alert" bên trong. */
export function toasts(page: Page): Locator {
  return page.getByRole('region', { name: t('Thông báo trạng thái') });
}

/** Mở popover thông báo ở viên nang góc trên phải và trả về dialog. */
export async function openNotifications(page: Page): Promise<Locator> {
  await page.getByRole('button', { name: tKey('common.notifications'), exact: true }).click();
  const dialog = page.getByRole('dialog', { name: tKey('common.notifications') });
  await expect(dialog).toBeVisible();
  return dialog;
}

/** Client API trực tiếp (X-Dev-User) cho bước chuẩn bị/kiểm chéo không có trên UI. */
export async function apiAs(principalId: string): Promise<APIRequestContext> {
  return request.newContext({ baseURL: `${API_URL}/`, extraHTTPHeaders: { 'X-Dev-User': principalId } });
}

/** Mục agent trong sidebar (agent đích lấy từ API); neo theo agent_id (`data-agent-id`), không theo tên hiển thị. */
export function sidebarAgent(page: Page, agentId: string): Locator {
  return page.getByRole('region', { name: t('Agent & cuộc trò chuyện') }).locator(`[data-agent-id="${agentId}"]`);
}

/** Trang Thành viên → chọn agent trong danh bạ (theo tên hiển thị) → hồ sơ agent; trả về hồ sơ (article). */
export async function openAgentProfile(page: Page, name: string | RegExp): Promise<Locator> {
  await page.getByRole('button', { name: 'Thành viên', exact: true }).click();
  await page.getByRole('complementary', { name: 'Danh bạ' }).getByRole('button', { name: typeof name === 'string' ? new RegExp(`^${name}`) : name }).click();
  const profile = page.getByRole('article', { name });
  await expect(profile).toBeVisible();
  return profile;
}

/** Mở tab Cấu hình trong hồ sơ agent (trang Thành viên); trả về form sửa cấu hình. */
export async function openAgentConfig(page: Page, name: string | RegExp): Promise<Locator> {
  const profile = await openAgentProfile(page, name);
  await profile.getByRole('tab', { name: 'Cấu hình', exact: true }).click();
  const form = profile.getByRole('form', { name: 'Sửa cấu hình agent' });
  await expect(form).toBeVisible();
  return form;
}

/** Mục "Template" ở điều hướng chính (người có quyền sửa Template, vd org-admin) → trả về menu "Các mục cấu hình". */
export async function openTemplateEditor(page: Page): Promise<Locator> {
  await page.getByRole('navigation', { name: 'Điều hướng chính' }).getByRole('button', { name: 'Template', exact: true }).click();
  const nav = page.getByRole('navigation', { name: 'Các mục cấu hình' });
  await expect(nav).toBeVisible();
  return nav;
}

/**
 * Trình sửa Template → nhóm "Agent" (mặc định đóng) → agent theo tên hiển thị; trả về vùng của agent (đang khóa sửa).
 * Neo trong menu "Các mục cấu hình" vì sidebar có nút trùng tên agent.
 */
export async function selectTemplateAgent(page: Page, name: string): Promise<Locator> {
  const nav = await openTemplateEditor(page);
  const group = nav.getByRole('button', { name: /^Agent( \d+)?$/ });
  if ((await group.getAttribute('aria-expanded')) !== 'true') await group.click();
  await nav.getByRole('button', { name, exact: true }).click();
  const region = page.getByRole('region', { name, exact: true });
  await expect(region).toBeVisible();
  return region;
}

/** Như selectTemplateAgent rồi mở khóa "Chỉnh sửa agent"; trả về vùng của agent. */
export async function editTemplateAgent(page: Page, name: string): Promise<Locator> {
  const region = await selectTemplateAgent(page, name);
  await region.getByRole('button', { name: 'Chỉnh sửa agent' }).click();
  return region;
}

/** Ô chọn nhiều của trình sửa Template ("Chọn <nhãn>"): tick các mục theo tên rồi đóng danh sách. */
export async function pickTemplateOptions(page: Page, scope: Locator, label: string, values: string[]): Promise<void> {
  await scope.getByRole('button', { name: `Chọn ${label}`, exact: true }).click();
  const panel = scope.getByRole('group', { name: label, exact: true });
  for (const value of values) await panel.getByRole('checkbox', { name: value, exact: true }).check();
  await page.keyboard.press('Escape');
}

/** Thanh "Lưu thay đổi" của trình sửa Template: ghi chú bắt buộc → "Lưu thành vN" → toast; trả về version mới. */
export async function saveTemplate(page: Page, note: string): Promise<number> {
  const bar = page.getByRole('region', { name: 'Lưu thay đổi' });
  await bar.getByRole('textbox', { name: 'Ghi chú thay đổi (bắt buộc)' }).fill(note);
  const button = bar.getByRole('button', { name: /^Lưu thành v\d+$/ });
  const version = Number((await button.textContent())?.match(/v(\d+)/)?.[1]);
  await button.click();
  await expect(toasts(page)).toContainText(`Đã lưu thành v${version}.`);
  return version;
}

/** Vùng nguy hiểm của agent trong trình sửa Template: "Tắt agent" → gõ đúng tên hiển thị → xác nhận → toast. */
export async function disableTemplateAgent(page: Page, name: string): Promise<Locator> {
  const region = await selectTemplateAgent(page, name);
  const danger = region.getByRole('region', { name: 'Vùng nguy hiểm' });
  await danger.getByRole('button', { name: 'Tắt agent', exact: true }).click();
  const confirm = page.getByRole('dialog', { name: `Tắt agent ${name}?` });
  await confirm.getByRole('textbox', { name: 'Tên agent để xác nhận' }).fill(name);
  await confirm.getByRole('button', { name: 'Tôi hiểu, tắt agent này' }).click();
  await expect(confirm).toBeHidden();
  await expect(toasts(page)).toContainText(/Đã tắt agent [^ ]+ \(v\d+\)\./);
  return danger;
}

/**
 * Đặt chế độ duyệt của người dùng qua API (Spec 054 §1; mặc định `auto` bỏ qua cổng "điều tra không?").
 * Spec cần cổng thì đặt `plan_first` và trả lại `auto` khi xong để không ảnh hưởng spec khác dùng chung người mẫu.
 */
export async function setApprovalMode(principalId: string, mode: 'auto' | 'plan_first'): Promise<void> {
  const api = await apiAs(principalId);
  const current = await (await api.get('me/preferences')).json();
  if (current.approval_mode !== mode) {
    const saved = await api.put('me/preferences', {
      headers: { 'Idempotency-Key': `e2e-approval-${principalId}-${mode}-${Date.now()}` },
      data: { approval_mode: mode, expected_version: current.version },
    });
    expect(saved.ok()).toBe(true);
  }
  await api.dispose();
}

/** Mở mục Kết nối trong Cài đặt (Spec 016 §5): menu tài khoản ở chân sidebar → "Cài đặt" → menu con "Kết nối". Ngay sau
 * khi đăng nhập, workspace còn đang tải và vẽ lại có thể nuốt cú bấm vào menu: thử lại tới khi trang Cài đặt mở. */
export async function openConnections(page: Page) {
  const settings = page.getByRole('navigation', { name: t('Mục cài đặt') });
  await expect(async () => {
    if (!(await settings.isVisible())) {
      await openNav(page);
      await personaButton(page).click();
      await page.getByRole('menuitem', { name: t('Cài đặt'), exact: true }).click({ timeout: 3_000 });
    }
    await expect(settings).toBeVisible({ timeout: 3_000 });
  }).toPass({ timeout: 30_000 });
  await settings.getByRole('link', { name: tKey('settings.nav.connectors'), exact: true }).click();
}

/**
 * Spec 175: chế độ tài khoản của connector có cả hai loại (Google), đặt ở org gốc qua API. Các spec dùng chung DB nên spec
 * nào cần một chế độ thì đặt rõ ở đầu (org E2E chưa có dòng nào thì theo mặc định của danh mục: Của từng người).
 */
export async function setAccountMode(principalId: string, connectorId: string, mode: 'personal' | 'shared'): Promise<void> {
  const api = await apiAs(principalId);
  const listing = await (await api.get('connectors')).json();
  const item = listing.items.find((entry: { connector_id: string }) => entry.connector_id === connectorId);
  expect(item, `connector ${connectorId}`).toBeTruthy();
  if (item.account_mode !== mode) {
    const saved = await api.put(`connectors/${connectorId}/account-mode`, {
      headers: { 'Idempotency-Key': `e2e-mode-${connectorId}-${mode}-${Date.now()}` },
      data: { mode, expected_version: item.account_mode_version },
    });
    expect(saved.status(), await saved.text()).toBe(200);
  }
  await api.dispose();
}
