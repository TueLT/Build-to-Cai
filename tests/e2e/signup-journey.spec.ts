import type { Page } from '@playwright/test';
import { closeNav, expect, inLanguage, openNav, t, tKey, test } from './support/journey';

/**
 * Hành trình J1 (plan production 21/10/2026): người mới đăng nhập bằng Google, tạo tổ chức và vào workspace của Template
 * khởi đầu (Spec 057 §1, Spec 089, Spec 098); lần sau cùng tài khoản Google vào thẳng tổ chức đó.
 *
 * Google là Google giả của E2E (tools/e2e/fake_google_signin.py): API chạy đúng luồng OIDC thật (PKCE S256, state, nonce,
 * ID token RS256 xác minh theo JWKS), chỉ ba endpoint trỏ về loopback (`CAI_GOOGLE_SIGNIN_FAKE_URL`, chỉ CAI_ENV=test).
 * Bước "chọn Template" (Spec 162): màn tạo tổ chức liệt kê các Template `signup: true` của thư viện (E2E thêm `content_team`
 * từ danh mục test); người dùng chọn Template khởi đầu. Payload của lựa chọn khác kiểm ở library.spec.ts (`@ns:ON-6`).
 */

// Email riêng mỗi lần chạy: test không phụ thuộc dữ liệu của lần chạy trước (CAI_E2E_REUSE_SERVER giữ DB).
const RUN = Date.now().toString(36);
const EMAIL = `j1-${RUN}@example.test`;
const NAME = 'Nguyễn Thị Sáng Lập';
const ORG_NAME = `Công ty Hành trình J1 ${RUN}`;
// Tên Template trong thư viện có bản theo ngôn ngữ (templates/starter/library.yaml, fixture catalog/content_team).
const STARTER = { vi: 'Khởi đầu với trợ lý quản trị', en: 'Start with an admin assistant' };
const CONTENT_TEAM = { vi: 'Đội nội dung', en: 'Content team' };

/** Từ trang đăng nhập cAI qua trang chọn tài khoản của Google giả, quay về cAI. */
async function signInWithGoogle(page: Page, email: string, name: string): Promise<void> {
  await page.goto('/login');
  await page.getByRole('link', { name: t('Đăng nhập bằng Google') }).click();
  await expect(page.getByRole('heading', { name: 'Chọn tài khoản Google (giả lập E2E)' })).toBeVisible();
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Tên').fill(name);
  await page.getByRole('button', { name: 'Tiếp tục' }).click();
}

test('J1: đăng nhập bằng Google, chọn Template, tạo tổ chức, vào workspace; lần sau vào thẳng tổ chức @goal:J1', async ({ page }) => {
  await signInWithGoogle(page, EMAIL, NAME);

  // Tài khoản Google chưa thuộc tổ chức nào → màn tạo tổ chức, tên lấy từ Google.
  await expect(page).toHaveURL(/\/signup$/);
  const form = page.getByRole('form', { name: tKey('auth.signup.title') });
  await expect(page.getByTestId('signup-account')).toContainText(EMAIL);
  await expect(form.getByLabel(t('Tên của bạn'))).toHaveValue(NAME);
  // Thiếu tên tổ chức: báo lỗi tại chỗ, không gửi.
  await form.getByRole('button', { name: tKey('auth.signup.submit') }).click();
  await expect(form.getByRole('alert')).toHaveText(t('Vui lòng nhập tên tổ chức'));
  // Chọn Template trong thư viện: Template khởi đầu chọn sẵn, có Template khác để chọn.
  const templates = form.getByRole('radiogroup', { name: t('Bắt đầu với') });
  await expect(templates.getByRole('radio', { name: inLanguage(CONTENT_TEAM) })).not.toBeChecked();
  await templates.getByRole('radio', { name: inLanguage(STARTER) }).check();
  await expect(templates.getByRole('radio', { name: inLanguage(STARTER) })).toBeChecked();
  await form.getByLabel(t('Tên tổ chức')).fill(ORG_NAME);
  await form.getByRole('button', { name: tKey('auth.signup.submit') }).click();

  // Template khởi đầu bật tài khoản Google cá nhân: như lần đăng nhập đầu, cAI mời kết nối Calendar cùng tài khoản
  // (màn đồng ý giả của connector kit, Spec 131: không gọi Google). `login_hint` đưa tài khoản vừa đăng nhập lên đầu.
  await expect(page.getByRole('heading', { name: 'Google Workspace (giả lập) — cho phép cAI truy cập' })).toBeVisible();
  const allow = page.getByRole('link', { name: /^Cho phép bằng / });
  await expect(allow.first()).toHaveText(`Cho phép bằng ${EMAIL}`);
  await allow.first().click();

  // Người tạo là quản trị viên của tổ chức mới, phiên là cookie (không phải người mẫu).
  await expect(page).toHaveURL(/\/overview/);
  await expect(page.getByText(t('Đã kết nối Google Calendar.'))).toBeVisible();
  const account = page.getByRole('button', { name: t('Tài khoản: {{name}}', { name: NAME }) });
  await openNav(page);
  await expect(account).toBeVisible();
  await closeNav(page);
  // Hỏi API bằng chính trình duyệt (cookie phiên `Secure`, httpOnly): danh tính là phiên Google, không phải người mẫu.
  const me = await page.evaluate(async () => {
    const response = await fetch('/api/v1/auth/me');
    return { status: response.status, body: await response.json() };
  });
  expect(me.status).toBe(200);
  expect(me.body).toMatchObject({ auth_method: 'google', display_name: NAME, google_email: EMAIL,
    org_id: `org-cong-ty-hanh-trinh-j1-${RUN}` });

  // Phiên giữ qua tải lại.
  await page.reload();
  await openNav(page);
  await expect(account).toBeVisible();

  // Đăng xuất rồi đăng nhập lại cùng tài khoản Google: vào thẳng tổ chức, không qua màn tạo tổ chức.
  await account.click();
  await page.getByRole('menuitem', { name: t('Đăng xuất') }).click();
  await expect(page).toHaveURL(/\/login/);
  await signInWithGoogle(page, EMAIL, NAME);
  // Calendar đã kết nối nên không hỏi lại.
  await expect(page).toHaveURL(/\/overview/);
  await openNav(page);
  await expect(page.getByRole('button', { name: t('Tài khoản: {{name}}', { name: NAME }) })).toBeVisible();
});
