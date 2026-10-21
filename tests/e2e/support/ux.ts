import { expect, type Page } from '@playwright/test';

/**
 * Đăng nhập bằng người mẫu cho test UX (Spec 140), theo màn đăng nhập hiện tại: chọn người, "Vào bằng người mẫu", chờ nút
 * tài khoản ở chân sidebar. `language` đặt trước khi trang tải (localStorage `cai-language`).
 */
export async function signIn(page: Page, principalId: string, language: 'vi' | 'en' = 'vi'): Promise<void> {
  await page.addInitScript((lng) => {
    if (!window.localStorage.getItem('cai-language')) window.localStorage.setItem('cai-language', lng);
  }, language);
  await page.goto('/login');
  const en = language === 'en';
  await page.getByRole('button', { name: en ? /Choose a sample person/ : 'Chọn người dùng mẫu' }).click();
  await page.locator(`[role="option"][data-value="${principalId}"]`).click();
  await page.getByRole('button', { name: en ? /Continue as sample person/ : 'Vào bằng người mẫu' }).click();
  await expect(accountButton(page, language)).toBeVisible();
}

export function accountButton(page: Page, language: 'vi' | 'en' = 'vi') {
  return page.getByRole('button', { name: language === 'en' ? /^Account:/ : /^Tài khoản:/ });
}

/** Đăng xuất qua menu tài khoản (không còn bộ đổi người trong app). */
export async function signOut(page: Page): Promise<void> {
  await accountButton(page).click();
  await page.getByRole('menuitem', { name: 'Đăng xuất' }).click();
  await expect(page.getByRole('button', { name: 'Chọn người dùng mẫu' })).toBeVisible();
}
