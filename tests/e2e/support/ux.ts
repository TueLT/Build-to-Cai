import { expect, type Page } from '@playwright/test';
import { openNav, t, uiLanguage } from './journey';

/**
 * Đăng nhập bằng người mẫu cho test UX (Spec 140), theo màn đăng nhập hiện tại: chọn người, "Vào bằng người mẫu", chờ vùng
 * nội dung và nút tài khoản ở chân sidebar. `language` đặt trước khi trang tải (localStorage `cai-language`); mặc định
 * là ngôn ngữ của project (journey.ts: tiếng Việt, trừ project tiếng Anh của hành trình).
 */
export async function signIn(page: Page, principalId: string, language: 'vi' | 'en' = uiLanguage()): Promise<void> {
  await page.addInitScript((lng) => {
    if (!window.localStorage.getItem('cai-language')) window.localStorage.setItem('cai-language', lng);
  }, language);
  await page.goto('/login');
  const en = language === 'en';
  await page.getByRole('button', { name: en ? /Choose a sample person/ : 'Chọn người dùng mẫu' }).click();
  await page.locator(`[role="option"][data-value="${principalId}"]`).click();
  await page.getByRole('button', { name: en ? /Continue as sample person/ : 'Vào bằng người mẫu' }).click();
  // Vùng nội dung của app (điện thoại: thanh bên là drawer đang đóng, nút tài khoản ẩn tới khi mở drawer).
  await expect(page.locator('main#main')).toBeVisible();
  await expect(page.locator('aside.sidebar [aria-label^="Tài khoản:"], aside.sidebar [aria-label^="Account:"]')).toHaveCount(1);
}

export function accountButton(page: Page, language: 'vi' | 'en' = uiLanguage()) {
  return page.getByRole('button', { name: language === 'en' ? /^Account:/ : /^Tài khoản:/ });
}

/** Đăng xuất qua menu tài khoản (không còn bộ đổi người trong app). Điện thoại: mở drawer để tới nút tài khoản. */
export async function signOut(page: Page): Promise<void> {
  await openNav(page);
  await accountButton(page).click();
  await page.getByRole('menuitem', { name: t('Đăng xuất') }).click();
  await expect(page.getByRole('button', { name: uiLanguage() === 'en' ? /Choose a sample person/ : 'Chọn người dùng mẫu' }))
    .toBeVisible();
}

/**
 * Giả lập "người mới" trên DB E2E dùng chung (Spec 140 §1): danh sách hội thoại và việc rỗng, preference chưa lưu
 * (version 0, chưa chọn ngôn ngữ), để thẻ "Bắt đầu với cAI" hiện dù người mẫu đã dùng app ở spec khác. Gỡ bằng
 * `page.unrouteAll`.
 */
export async function asNewcomer(page: Page): Promise<void> {
  const empty = JSON.stringify({ items: [], next_cursor: null });
  await page.route(/\/api\/v1\/conversations(\?.*)?$/, (route) => (route.request().method() === 'GET'
    ? route.fulfill({ status: 200, contentType: 'application/json', body: empty }) : route.continue()));
  await page.route(/\/api\/v1\/tasks(\?.*)?$/, (route) => (route.request().method() === 'GET'
    ? route.fulfill({ status: 200, contentType: 'application/json', body: empty }) : route.continue()));
  await page.route(/\/api\/v1\/me\/preferences$/, async (route) => {
    if (route.request().method() !== 'GET') return route.continue();
    const response = await route.fetch();
    return route.fulfill({ response, json: { ...(await response.json()), version: 0, locale: null } });
  });
}
