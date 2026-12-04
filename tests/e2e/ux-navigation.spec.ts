import { expect, test, type APIRequestContext } from '@playwright/test';
import { accountButton, signIn } from './support/ux';

/**
 * Spec 140 D4, D5, D18 (north-star NV-1, NV-2, NV-3, CV-16): bảng tìm kiếm và lệnh, phím tắt, tìm trên điện thoại theo
 * loại, đổi tên và tìm cuộc trò chuyện theo nội dung tin nhắn (không dấu). Cuộc trò chuyện được tạo qua API như web gửi
 * (người mẫu `user-sample-manager`, agent `sample-orchestrator`); nội dung có mã ngẫu nhiên để không trùng lần chạy khác.
 */
const MANAGER = 'user-sample-manager';
const API = `http://127.0.0.1:${process.env.CAI_E2E_API_PORT ?? '8000'}/api/v1`;

async function setLocale(request: APIRequestContext, locale: 'vi' | 'en'): Promise<void> {
  const headers = { 'X-Dev-User': MANAGER };
  const current = await (await request.get(`${API}/me/preferences`, { headers })).json();
  if (current.locale === locale) return;
  const saved = await request.put(`${API}/me/preferences`, { headers: {
    ...headers, 'Idempotency-Key': crypto.randomUUID(),
  }, data: { expected_version: current.version, locale } });
  expect(saved.ok(), await saved.text()).toBe(true);
}

test.beforeEach(async ({ request }) => setLocale(request, 'vi'));
test.afterEach(async ({ request }) => setLocale(request, 'vi'));

async function seedConversation(request: APIRequestContext, text: string): Promise<string> {
  const headers = { 'X-Dev-User': MANAGER, 'Idempotency-Key': crypto.randomUUID() };
  const created = await request.post(`${API}/conversations`, { headers, data: { target_agent_id: 'sample-orchestrator' } });
  expect(created.status()).toBe(201);
  const conversationId = (await created.json()).conversation_id as string;
  const sent = await request.post(`${API}/conversations/${conversationId}/messages`, {
    headers: { ...headers, 'Idempotency-Key': crypto.randomUUID() },
    data: { text, target_agent_id: 'sample-orchestrator' },
  });
  expect(sent.status()).toBe(202);
  return conversationId;
}

test('Ctrl K đi tới trang, ? mở phím tắt, g rồi m sang Thành viên @goal:E1 @ns:NV-1 @ns:NV-2', async ({ page }) => {
  await signIn(page, MANAGER);
  await page.keyboard.press('Control+K');
  const palette = page.getByRole('dialog', { name: 'Tìm kiếm và lệnh' });
  await expect(palette).toBeVisible();
  const input = palette.getByRole('combobox');
  await expect(input).toBeFocused();
  await input.fill('cong viec');
  await expect(palette.getByRole('option', { name: /Công việc/ }).first()).toHaveAttribute('aria-selected', 'true');
  await input.press('Enter');
  await expect(palette).toBeHidden();
  await expect(page).toHaveURL(/\/tasks$/);

  await page.keyboard.press('Shift+?');
  const shortcuts = page.getByRole('dialog', { name: 'Phím tắt' });
  await expect(shortcuts).toBeVisible();
  await expect(shortcuts.getByText('Mở tìm kiếm và lệnh')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(shortcuts).toBeHidden();

  await page.keyboard.press('g');
  await page.keyboard.press('m');
  await expect(page).toHaveURL(/\/members$/);

  // Nút "Tìm kiếm" ở thanh bên mở cùng bảng; lệnh đổi ngôn ngữ chạy từ bảng.
  await page.getByRole('button', { name: 'Tìm kiếm', exact: true }).click();
  await palette.getByRole('combobox').fill('english');
  const localeEnglish = page.waitForResponse((response) =>
    response.request().method() === 'PUT' && response.url().endsWith('/api/v1/me/preferences'));
  await palette.getByRole('combobox').press('Enter');
  expect((await localeEnglish).ok()).toBe(true);
  await expect(page.getByRole('button', { name: 'Search', exact: true })).toBeVisible({ timeout: 60_000 });
  await expect(page.locator('html')).toHaveAttribute('lang', 'en');
  // Ngôn ngữ lưu ở tài khoản: trả lại tiếng Việt cho các test khác dùng cùng người mẫu.
  await page.keyboard.press('Control+K');
  await page.getByRole('dialog', { name: 'Search and commands' }).getByRole('combobox').fill('tieng viet');
  const localeVietnamese = page.waitForResponse((response) =>
    response.request().method() === 'PUT' && response.url().endsWith('/api/v1/me/preferences'));
  await page.keyboard.press('Enter');
  expect((await localeVietnamese).ok()).toBe(true);
  await expect(page.locator('html')).toHaveAttribute('lang', 'vi');
});

test('đổi tên cuộc trò chuyện và tìm theo nội dung tin nhắn không dấu @goal:E1 @ns:CV-16 @ns:NV-1', async ({ page, request }) => {
  const code = `QX${Date.now().toString(36).toUpperCase()}`;
  const conversationId = await seedConversation(request, `Kiểm tra lô hàng ${code} tại kho Bình Dương`);
  await signIn(page, MANAGER);

  // Đổi tên ở thanh bên: bút chì → ô nhập → Enter.
  await page.goto(`/conversations/${conversationId}`);
  // Nút đổi tên/xóa chỉ hiện khi rê chuột hoặc focus trong dòng (Spec 140 §6).
  await page.locator('aside.sidebar .conversation.active').hover();
  const rename = page.getByRole('button', { name: /^Đổi tên cuộc trò chuyện/ }).first();
  await rename.click();
  const nameInput = page.getByRole('textbox', { name: 'Tên cuộc trò chuyện' });
  await nameInput.fill(`Lô ${code}`);
  await nameInput.press('Enter');
  // Tên dòng có thể kèm trạng thái (vd. "Đang chờ bạn duyệt", Spec 140 §6) sau tiêu đề.
  await expect(page.getByRole('button', { name: new RegExp(`^Lô ${code}(\\s|$)`) })).toBeVisible();

  // Tìm "lo hang <mã> binh duong" (không dấu) ra tin nhắn; Enter mở đúng cuộc trò chuyện.
  await page.goto('/workspace');
  await expect(accountButton(page)).toBeVisible();
  await page.keyboard.press('Control+K');
  const palette = page.getByRole('dialog', { name: 'Tìm kiếm và lệnh' });
  await palette.getByRole('combobox').fill(`lo hang ${code.toLowerCase()} binh duong`);
  const messages = palette.getByRole('group', { name: 'Tin nhắn' });
  await expect(messages.getByRole('option').first()).toContainText(`Lô ${code}`);
  await expect(messages.getByRole('option').first()).toContainText(code);
  await palette.getByRole('button', { name: 'Tin nhắn' }).click();
  await palette.getByRole('combobox').press('Enter');
  await expect(page).toHaveURL(new RegExp(`/conversations/${conversationId}$`));

  // Tên đặt cũng tìm được ở nhóm "Cuộc trò chuyện".
  await page.keyboard.press('Control+K');
  await palette.getByRole('combobox').fill(`lo ${code.toLowerCase()}`);
  await expect(palette.getByRole('group', { name: 'Cuộc trò chuyện' }).getByRole('option', { name: new RegExp(`Lô ${code}`) }))
    .toBeVisible();
});

test.describe('điện thoại', () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });

  test('nút tìm ở thanh trên, lọc theo loại @goal:E1 @ns:NV-3', async ({ page }) => {
    await signIn(page, MANAGER);
    await page.getByRole('button', { name: 'Tìm kiếm', exact: true }).tap();
    const palette = page.getByRole('dialog', { name: 'Tìm kiếm và lệnh' });
    await expect(palette).toBeVisible();
    await palette.getByRole('button', { name: 'Agent', exact: true }).tap();
    const options = palette.getByRole('option');
    await expect(options.first()).toBeVisible();
    // Chỉ nhóm Agent khi đang lọc Agent.
    await expect(palette.getByRole('group')).toHaveCount(1);
    await expect(palette.getByRole('group', { name: 'Agent' })).toBeVisible();
    await palette.getByRole('button', { name: 'Đóng' }).tap();
    await expect(palette).toBeHidden();
  });
});
