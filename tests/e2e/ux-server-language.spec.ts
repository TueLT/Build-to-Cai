import { expect, test } from '@playwright/test';
import { signIn } from './support/ux';
import { apiAs, setApprovalMode } from './support/workspace';

/**
 * Spec 140 §8e (E2): tài khoản chọn tiếng Anh thì chữ platform viết cho người đó cũng là tiếng Anh, không chỉ chữ của web:
 * câu agent xin duyệt trong hội thoại và tiêu đề phiếu duyệt (`tests/e2e/model-scripts/language.json`: agent xin duyệt một
 * bước rồi kết thúc). Chế độ duyệt `plan_first` để phiếu không qua bộ duyệt tự động.
 */
const MANAGER = 'user-sample-manager';

async function setLocale(locale: 'vi' | 'en') {
  const api = await apiAs(MANAGER);
  const prefs = await (await api.get('me/preferences')).json();
  if (prefs.locale !== locale) {
    const saved = await api.put('me/preferences', { data: { expected_version: prefs.version, locale },
      headers: { 'Idempotency-Key': crypto.randomUUID() } });
    expect(saved.ok()).toBe(true);
  }
  await api.dispose();
}

test.afterEach(async () => {
  // DB E2E dùng chung: người mẫu về lại tiếng Việt và chế độ duyệt mặc định.
  await setLocale('vi');
  await setApprovalMode(MANAGER, 'auto');
});

test('tài khoản tiếng Anh: câu xin duyệt và tiêu đề phiếu do platform viết là tiếng Anh @goal:E2', async ({ page }) => {
  await setApprovalMode(MANAGER, 'plan_first');
  await setLocale('en');
  await signIn(page, MANAGER, 'en');
  const row = page.getByRole('region', { name: 'Agents & conversations' }).locator('[data-agent-id="sample-orchestrator"]');
  if ((await row.getAttribute('aria-expanded')) !== 'true') await row.click();
  await page.locator('[data-agent-threads="sample-orchestrator"]').getByRole('button', { name: 'New conversation', exact: true })
    .click();
  const composer = page.getByRole('combobox', { name: 'Type a request for the agent…' });
  await composer.fill('Check the weekly stock (LANG-E2E).');
  await composer.press('Enter');
  await expect(page).toHaveURL(/\/conversations\/(?!new)[^/]+$/);

  const main = page.locator('main#main');
  await expect(main.getByText(/asks for approval before this step: Read the weekly stock summary \(LANG-E2E\)/))
    .toBeVisible();
  await expect(main.getByText('Reason: The request covers every warehouse')).toBeVisible();
  await expect(main).not.toContainText('xin duyệt');

  await page.getByRole('button', { name: 'Open approval', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'Approval request' });
  await expect(dialog.getByRole('heading', { level: 3 })).toHaveText(/^Approve a step by /);
  await expect(dialog).not.toContainText('Duyệt bước của');
});
