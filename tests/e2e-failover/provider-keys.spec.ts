import { expect, test, type Browser, type Page } from '@playwright/test';

/**
 * Spec 121 (C3, AD-9): admin lưu khóa API Anthropic riêng của tổ chức ở Cài đặt › Nhà cung cấp model. Khóa sai bị nhà
 * cung cấp (giả, tools/e2e/fake_providers.py) từ chối và không được lưu; khóa đúng được lưu, chỉ hiện 4 ký tự cuối, và lượt
 * agent sau đó gọi Claude bằng chính khóa đó (provider giả ghi 4 ký tự cuối của khóa mỗi request). Gỡ khóa thì quay về khóa
 * của nền tảng.
 */
const PROVIDERS = `http://127.0.0.1:${process.env.CAI_E2E_PROVIDER_PORT ?? '8767'}`;
const BAD_KEY = 'sk-ant-fixture-bad-key-0000-9999';
const GOOD_KEY = 'sk-ant-fixture-good-e2e-key-4242';

type Seen = { path: string; model: string | null; key: string }[];

async function signIn(page: Page, user: string) {
  await page.goto('/');
  await page.getByRole('button', { name: 'Chọn người dùng mẫu' }).click();
  await page.locator(`[role="option"][data-value="${user}"]`).click();
  await page.getByRole('button', { name: 'Vào bằng người mẫu' }).click();
  await expect(page).toHaveURL(/\/workspace$/);
}

async function managerAsks(browser: Browser, text: string) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await signIn(page, 'user-sample-manager');
  const agents = page.getByRole('region', { name: 'Agent & cuộc trò chuyện' });
  await agents.getByRole('button', { name: /^Điều phối rà soát kho/ }).first().click();
  await agents.getByRole('button', { name: 'Cuộc trò chuyện mới' }).first().click();
  const box = page.getByRole('combobox', { name: /^Nhập yêu cầu/ }).or(page.getByRole('textbox', { name: /^Nhập tin nhắn/ }));
  await box.first().fill(text);
  await box.first().press('Enter');
  return { context, page };
}

test('admin lưu khóa Anthropic riêng: khóa được kiểm, không hiện lại, lượt agent dùng khóa đó',
  { tag: ['@goal:C3', '@ns:AD-9'] }, async ({ page, browser, request }) => {
    await signIn(page, 'user-sample-admin');
    await page.goto('/settings/providers');
    await expect(page.getByRole('heading', { name: 'Nhà cung cấp model' })).toBeVisible();
    const anthropic = page.getByRole('article', { name: 'Anthropic' });
    await expect(anthropic.getByText('Dùng khóa của nền tảng')).toBeVisible();
    await expect(page.getByRole('article', { name: 'OpenAI' }).getByText('Dùng khóa của nền tảng')).toBeVisible();
    await page.screenshot({ path: 'test-results/provider-keys-1-platform.png', fullPage: true });

    const input = anthropic.getByLabel('Khóa API Anthropic');
    await input.fill(BAD_KEY);
    await anthropic.getByRole('button', { name: 'Lưu và kiểm tra' }).click();
    await expect(anthropic.getByText(/Anthropic từ chối khóa này/)).toBeVisible();
    await expect(input).toHaveValue('');
    await expect(anthropic.getByText('Dùng khóa của nền tảng')).toBeVisible();
    await page.screenshot({ path: 'test-results/provider-keys-2-rejected.png', fullPage: true });

    await input.fill(GOOD_KEY);
    await anthropic.getByRole('button', { name: 'Lưu và kiểm tra' }).click();
    await expect(page.getByText('Đã lưu khóa Anthropic ··4242.')).toBeVisible();
    await expect(anthropic.getByText('Khóa của tổ chức ··4242')).toBeVisible();
    await page.reload();
    await expect(page.getByRole('article', { name: 'Anthropic' }).getByText('Khóa của tổ chức ··4242')).toBeVisible();
    expect(await page.content()).not.toContain(GOOD_KEY);
    await page.screenshot({ path: 'test-results/provider-keys-3-saved.png', fullPage: true });

    // OpenAI giả từ chối khóa của nền tảng nên lượt chạy trên Claude dự phòng, bằng khóa của tổ chức.
    await request.delete(`${PROVIDERS}/__requests`);
    const manager = await managerAsks(browser, 'Tóm tắt tồn kho kho-b (FAILOVER-E2E-2001)');
    await expect(manager.page.getByRole('article', { name: 'Tin nhắn từ Điều phối rà soát kho' })
      .filter({ hasText: 'Claude dự phòng đã trả lời yêu cầu FAILOVER-E2E-2001.' })).toBeVisible({ timeout: 60_000 });
    await manager.page.screenshot({ path: 'test-results/provider-keys-4-answer.png', fullPage: true });
    await manager.context.close();
    const seen: Seen = await (await request.get(`${PROVIDERS}/__requests`)).json();
    const claude = seen.filter((item) => item.path === '/v1/messages');
    expect(claude.length).toBeGreaterThan(0);
    expect(claude.every((item) => item.key === '4242')).toBe(true);

    await page.reload();
    const card = page.getByRole('article', { name: 'Anthropic' });
    await card.getByRole('button', { name: 'Gỡ khóa' }).click();
    const dialog = page.getByRole('dialog', { name: 'Gỡ khóa Anthropic?' });
    await expect(dialog.getByText(/agent gọi model Anthropic bằng khóa của nền tảng/)).toBeVisible();
    await dialog.getByRole('button', { name: 'Gỡ khóa' }).click();
    await expect(card.getByText('Dùng khóa của nền tảng')).toBeVisible();
    await page.screenshot({ path: 'test-results/provider-keys-5-removed.png', fullPage: true });
  });
