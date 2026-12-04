import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { asNewcomer, signIn, signOut } from './support/ux';

/**
 * Spec 140 D15 (check E4): không có lỗi axe mức serious/critical (WCAG 2.1 A/AA) trên các trang hành trình, cho người dùng
 * thường và quản trị viên, tiếng Việt và tiếng Anh, desktop và điện thoại.
 */
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'];

async function seriousViolations(page: Page) {
  // Trang tải dữ liệu bất đồng bộ (stream SSE luôn mở nên không đợi "networkidle"): đợi hết khung chờ rồi mới quét.
  await page.waitForTimeout(800);
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0, { timeout: 10_000 }).catch(() => undefined);
  const result = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  return result.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical')
    .map((v) => `${v.id}: ${v.nodes.slice(0, 3).map((node) => node.target.join(' ')).join(' | ')}`);
}

const MEMBER_PAGES = ['/workspace', '/inbox', '/conversations/new', '/tasks', '/activity', '/members', '/settings/profile',
  '/settings/preferences', '/settings/notifications', '/settings/connectors', '/settings/approval', '/tickets',
  '/help#help-gettingStarted', '/khong-co-trang-nay'];
const ADMIN_PAGES = ['/overview', '/admin', '/template', '/library', '/library/catalog/ops_sample', '/tickets',
  '/settings/model', '/settings/providers', '/settings/usage', '/settings/data', '/help'];

test('trang đăng nhập', { tag: ['@goal:E4'] }, async ({ page }) => {
  await page.goto('/login');
  expect(await seriousViolations(page)).toEqual([]);
});

for (const language of ['vi', 'en'] as const) {
  test(`trang của người dùng (${language})`, { tag: ['@goal:E4'] }, async ({ page }) => {
    await signIn(page, 'user-sample-manager', language);
    for (const path of MEMBER_PAGES) {
      await page.goto(path);
      expect({ path, violations: await seriousViolations(page) }).toEqual({ path, violations: [] });
    }
  });
}

test('bảng tìm kiếm và danh sách phím tắt', { tag: ['@goal:E4'] }, async ({ page }) => {
  await signIn(page, 'user-sample-manager');
  await page.keyboard.press('Control+K');
  const palette = page.getByRole('dialog', { name: 'Tìm kiếm và lệnh' });
  await palette.getByRole('combobox').fill('kho');
  await expect(palette.getByRole('option').first()).toBeVisible();
  expect({ dialog: 'palette', violations: await seriousViolations(page) }).toEqual({ dialog: 'palette', violations: [] });
  await page.keyboard.press('Escape');
  await page.keyboard.press('Shift+?');
  await expect(page.getByRole('dialog', { name: 'Phím tắt' })).toBeVisible();
  expect({ dialog: 'shortcuts', violations: await seriousViolations(page) }).toEqual({ dialog: 'shortcuts', violations: [] });
});

test('hộp thoại góp ý và tab Góp ý của quản trị', { tag: ['@goal:E4'] }, async ({ page }) => {
  await signIn(page, 'user-sample-manager');
  await page.goto('/help');
  await page.getByRole('button', { name: /^Gửi góp ý/ }).click();
  await expect(page.getByRole('dialog', { name: 'Gửi góp ý' })).toBeVisible();
  expect({ dialog: 'feedback', violations: await seriousViolations(page) }).toEqual({ dialog: 'feedback', violations: [] });
  await page.keyboard.press('Escape');
  await signOut(page);
  await signIn(page, 'user-sample-admin');
  await page.goto('/admin');
  const feedbackTab = page.getByRole('tab', { name: 'Góp ý' });
  const retry = page.getByRole('button', { name: 'Thử lại' });
  await expect(feedbackTab.or(retry)).toBeVisible({ timeout: 30_000 });
  if (await retry.isVisible()) {
    // Vite dev server trên Windows đôi lúc lỗi tải chunk động; ErrorBoundary của sản phẩm phải phục hồi được bằng "Thử lại".
    await retry.click();
  }
  await expect(feedbackTab).toBeVisible({ timeout: 30_000 });
  await feedbackTab.click();
  expect({ tab: 'feedback', violations: await seriousViolations(page) }).toEqual({ tab: 'feedback', violations: [] });
});

test('thẻ Bắt đầu của người mới và hội thoại trống có gợi ý', { tag: ['@goal:E4'] }, async ({ page }) => {
  await asNewcomer(page);
  await signIn(page, 'user-sample-manager');
  const card = page.getByRole('region', { name: 'Bắt đầu với cAI' });
  await expect(card).toBeVisible();
  expect({ view: 'getting-started', violations: await seriousViolations(page) })
    .toEqual({ view: 'getting-started', violations: [] });
  await card.getByRole('button', { name: 'Bắt đầu với Điều phối rà soát kho' }).click();
  await expect(page.getByRole('group', { name: 'Gợi ý để bắt đầu' })).toBeVisible();
  expect({ view: 'starters', violations: await seriousViolations(page) }).toEqual({ view: 'starters', violations: [] });
  await page.unrouteAll({ behavior: 'ignoreErrors' });
});

test('trang của quản trị viên', { tag: ['@goal:E4'] }, async ({ page }) => {
  await signIn(page, 'user-sample-admin');
  for (const path of ADMIN_PAGES) {
    await page.goto(path);
    expect({ path, violations: await seriousViolations(page) }).toEqual({ path, violations: [] });
  }
});

test.describe('điện thoại', () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  test('trang của người dùng trên điện thoại', { tag: ['@goal:E4'] }, async ({ page }) => {
    await signIn(page, 'user-sample-manager');
    for (const path of ['/workspace', '/inbox', '/conversations/new', '/tasks', '/activity', '/settings', '/settings/notifications']) {
      await page.goto(path);
      expect({ path, violations: await seriousViolations(page) }).toEqual({ path, violations: [] });
    }
  });
});
