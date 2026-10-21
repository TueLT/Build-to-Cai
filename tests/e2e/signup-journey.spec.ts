import { expect, test, type Page } from '@playwright/test';

/**
 * Hành trình J1 (plan production 21/10/2026): người mới đăng nhập bằng Google, tạo tổ chức và vào workspace của Template
 * khởi đầu (Spec 057 §1, Spec 089, Spec 098); lần sau cùng tài khoản Google vào thẳng tổ chức đó.
 *
 * Google là Google giả của E2E (tools/e2e/fake_google_signin.py): API chạy đúng luồng OIDC thật (PKCE S256, state, nonce,
 * ID token RS256 xác minh theo JWKS), chỉ ba endpoint trỏ về loopback (`CAI_GOOGLE_SIGNIN_FAKE_URL`, chỉ CAI_ENV=test).
 * Bước "chọn Template" lúc đăng ký thuộc thư viện Template của bước 7 (spec 162): khi có, thêm vào test này.
 */

// Email riêng mỗi lần chạy: test không phụ thuộc dữ liệu của lần chạy trước (CAI_E2E_REUSE_SERVER giữ DB).
const RUN = Date.now().toString(36);
const EMAIL = `j1-${RUN}@example.test`;
const NAME = 'Nguyễn Thị Sáng Lập';
const ORG_NAME = `Công ty Hành trình J1 ${RUN}`;

/** Từ trang đăng nhập cAI qua trang chọn tài khoản của Google giả, quay về cAI. */
async function signInWithGoogle(page: Page, email: string, name: string): Promise<void> {
  await page.goto('/login');
  await page.getByRole('link', { name: 'Đăng nhập bằng Google' }).click();
  await expect(page.getByRole('heading', { name: 'Chọn tài khoản Google (giả lập E2E)' })).toBeVisible();
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Tên').fill(name);
  await page.getByRole('button', { name: 'Tiếp tục' }).click();
}

test('J1: đăng nhập bằng Google, tạo tổ chức, vào workspace; lần sau vào thẳng tổ chức @goal:J1', async ({ page }) => {
  await signInWithGoogle(page, EMAIL, NAME);

  // Tài khoản Google chưa thuộc tổ chức nào → màn tạo tổ chức, tên lấy từ Google.
  await expect(page).toHaveURL(/\/signup$/);
  const form = page.getByRole('form', { name: 'Tạo tổ chức' });
  await expect(page.getByTestId('signup-account')).toContainText(EMAIL);
  await expect(form.getByLabel('Tên của bạn')).toHaveValue(NAME);
  // Thiếu tên tổ chức: báo lỗi tại chỗ, không gửi.
  await form.getByRole('button', { name: 'Tạo tổ chức' }).click();
  await expect(form.getByRole('alert')).toHaveText('Vui lòng nhập tên tổ chức');
  await form.getByLabel('Tên tổ chức').fill(ORG_NAME);
  await form.getByRole('button', { name: 'Tạo tổ chức' }).click();

  // Template khởi đầu bật tài khoản Google cá nhân: như lần đăng nhập đầu, cAI mời kết nối Calendar cùng tài khoản
  // (MCP server Google chế độ fake, cũng không gọi Google).
  await expect(page.getByRole('heading', { name: 'Google (giả lập) — cho phép cAI truy cập' })).toBeVisible();
  await expect(page.getByText(EMAIL, { exact: true })).toBeVisible();
  await page.getByRole('link', { name: 'Cho phép', exact: true }).click();

  // Người tạo là quản trị viên của tổ chức mới, phiên là cookie (không phải người mẫu).
  await expect(page).toHaveURL(/\/overview/);
  await expect(page.getByText('Đã kết nối Google Calendar.')).toBeVisible();
  const account = page.getByRole('button', { name: `Tài khoản: ${NAME}` });
  await expect(account).toBeVisible();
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
  await expect(account).toBeVisible();

  // Đăng xuất rồi đăng nhập lại cùng tài khoản Google: vào thẳng tổ chức, không qua màn tạo tổ chức.
  await account.click();
  await page.getByRole('menuitem', { name: 'Đăng xuất' }).click();
  await expect(page).toHaveURL(/\/login/);
  await signInWithGoogle(page, EMAIL, NAME);
  // Calendar đã kết nối nên không hỏi lại.
  await expect(page).toHaveURL(/\/overview/);
  await expect(page.getByRole('button', { name: `Tài khoản: ${NAME}` })).toBeVisible();
});
