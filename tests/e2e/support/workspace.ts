import { expect, request, type APIRequestContext, type Locator, type Page } from '@playwright/test';

/**
 * Thao tác chung cho E2E Spec 011 §5. Người mẫu lấy từ people file fixture backend/tests/fixtures/people/people.yaml; backend
 * E2E chạy CAI_ENV=test với model scripted (tests/e2e/model-scripts), xem docs/development.md.
 */

export const API_URL = `http://127.0.0.1:${process.env.CAI_E2E_API_PORT ?? '8000'}/api/v1`;

/** Đăng nhập bằng người mẫu (chọn trong danh sách demo) và chờ workspace mount (nút tài khoản ở chân thanh bên). */
export async function loginAs(page: Page, principalId: string): Promise<void> {
  await page.goto('/');
  await page.getByRole('button', { name: 'Chọn người dùng mẫu' }).click();
  await page.locator(`[role="option"][data-value="${principalId}"]`).click();
  await page.getByRole('button', { name: 'Vào bằng người mẫu' }).click();
  await expect(personaButton(page)).toBeVisible();
}

/** Nút tài khoản ở chân thanh bên (tên "Tài khoản: <tên hiển thị>"). */
export function personaButton(page: Page): Locator {
  return page.getByRole('button', { name: /^Tài khoản:/ });
}

/** Đổi người mẫu: app không còn bộ đổi người tại chỗ, nên đăng xuất qua menu tài khoản rồi đăng nhập lại. */
export async function switchPersona(page: Page, principalId: string, displayName: string): Promise<void> {
  await personaButton(page).click();
  await page.getByRole('menuitem', { name: 'Đăng xuất' }).click();
  await expect(page.getByRole('button', { name: 'Chọn người dùng mẫu' })).toBeVisible();
  await page.getByRole('button', { name: 'Chọn người dùng mẫu' }).click();
  await page.locator(`[role="option"][data-value="${principalId}"]`).click();
  await page.getByRole('button', { name: 'Vào bằng người mẫu' }).click();
  await expect(personaButton(page)).toContainText(displayName);
}

export function composer(page: Page): Locator {
  return page.getByRole('combobox', { name: 'Nhập yêu cầu gửi cho agent…' });
}

/** Mở hội thoại mới từ sidebar, chọn agent đích (nếu có) rồi gửi tin nhắn đầu tiên. */
export async function startConversation(page: Page, text: string, agentId?: string): Promise<string> {
  await page.getByRole('button', { name: 'Hội thoại mới', exact: true }).first().click();
  if (agentId) {
    await page.getByRole('button', { name: 'Agent đích' }).click();
    await page.getByRole('option', { name: new RegExp(agentId) }).click();
  }
  await composer(page).fill(text);
  await composer(page).press('Enter');
  await expect(page).toHaveURL(/\/conversations\/(?!new)[^/]+$/);
  return page.url();
}

/** Mở phiếu duyệt từ khối hoạt động của hội thoại, duyệt, chờ bản ghi chuyển việc thành công. */
export async function approveFromConversation(page: Page): Promise<Locator> {
  await page.getByRole('button', { name: 'Mở phiếu duyệt' }).click();
  const dialog = page.getByRole('dialog', { name: 'Phiếu duyệt' });
  await expect(dialog.getByTestId('approval-kind')).toBeVisible();
  return dialog;
}

export async function submitApproval(dialog: Locator): Promise<void> {
  await dialog.getByRole('radio', { name: /^Duyệt/ }).check();
  await dialog.getByRole('button', { name: 'Duyệt và cho chạy' }).click();
  await expect(dialog.getByText('Đã chuyển việc', { exact: true })).toBeVisible();
  await dialog.getByRole('button', { name: 'Đóng' }).first().click();
  await expect(dialog).toBeHidden();
}

/** Mở popover thông báo ở viên nang góc trên phải và trả về dialog. */
export async function openNotifications(page: Page): Promise<Locator> {
  await page.getByRole('button', { name: 'Thông báo', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'Thông báo' });
  await expect(dialog).toBeVisible();
  return dialog;
}

/** Client API trực tiếp (X-Dev-User) cho bước chuẩn bị/kiểm chéo không có trên UI. */
export async function apiAs(principalId: string): Promise<APIRequestContext> {
  return request.newContext({ baseURL: `${API_URL}/`, extraHTTPHeaders: { 'X-Dev-User': principalId } });
}

/** Mục agent trong sidebar (agent đích lấy từ API); neo theo agent_id ở title, không theo tên hiển thị. */
export function sidebarAgent(page: Page, agentId: string): Locator {
  return page.getByRole('region', { name: 'Agents & conversations' }).getByTitle(agentId, { exact: true });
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

/** Mở mục Kết nối trong Cài đặt (Spec 016 §5): menu tài khoản ở chân sidebar → "Cài đặt" → menu con "Kết nối". */
export async function openConnections(page: Page) {
  await page.getByRole('button', { name: /^Tài khoản:/ }).click();
  await page.getByRole('menuitem', { name: 'Cài đặt', exact: true }).click();
  await page.getByRole('navigation', { name: 'Mục cài đặt' }).getByRole('link', { name: 'Kết nối', exact: true }).click();
}
