import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { signIn } from './support/ux';

/**
 * Spec 114 (AD-2): quản trị viên org gốc mời một người vào space bằng link (chọn space và role trong space), sao chép link;
 * người được mời mở link ở trình duyệt khác, đăng nhập bằng Google (Google giả của E2E, tools/e2e/fake_google_signin.py,
 * luồng OIDC thật của API), nhận lời mời và vào thẳng space. Link chỉ dùng được một lần. Lời mời qua email hiện trong danh
 * sách lời mời đang chờ và thu hồi được (email đi qua outbox, kiểm ở backend/tests/integration/test_invites.py).
 *
 * Space mở riêng mỗi lần chạy (API của màn Spaces, quyền `space.manage` của admin mẫu) để người mới không đổi role của
 * org-sample mà các test khác dùng: người được mời chỉ có role trong space.
 */

const RUN = Date.now().toString(36);
const ADMIN = 'user-sample-admin';
const SPACE = `Nhóm lời mời E2E ${RUN}`;
const INVITEE_EMAIL = `moi-${RUN}@example.test`;
const INVITEE_NAME = 'Phạm Thị Được Mời';

async function expectNoAxeViolations(page: Page) {
  const scan = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']).analyze();
  expect(scan.violations.map((violation) => violation.id)).toEqual([]);
}

async function openInvites(page: Page) {
  // Người chỉ có quyền quản trị không vào được màn Thành viên: lời mời ở tab "Lời mời" của trang Quản trị.
  await page.goto('/admin');
  await page.getByRole('tab', { name: 'Lời mời' }).click();
  await page.getByRole('button', { name: 'Mời người' }).click();
}

async function openSpace(page: Page): Promise<string> {
  const headers = { 'X-Dev-User': ADMIN, 'Idempotency-Key': `e2e-${RUN}-${Math.random()}` };
  const overview = await page.request.get('/api/v1/admin/spaces', { headers: { 'X-Dev-User': ADMIN } });
  expect(overview.ok()).toBe(true);
  const templateId = (await overview.json()).templates[0].template_id as string;
  const opened = await page.request.post('/api/v1/admin/spaces', {
    headers, data: { name: SPACE, template_id: templateId, members: [] },
  });
  expect(opened.status(), await opened.text()).toBe(201);
  return (await opened.json()).org_id as string;
}

test('mời người vào space bằng link; người đó đăng nhập Google, nhận lời mời và vào space; link dùng một lần',
  { tag: ['@ns:AD-2', '@goal:B5'] }, async ({ page, browser }, testInfo) => {
    await signIn(page, ADMIN);
    const spaceId = await openSpace(page);

    await openInvites(page);
    const dialog = page.getByRole('dialog', { name: 'Mời người vào tổ chức' });
    await expect(dialog).toBeVisible();
    await dialog.getByRole('radio', { name: 'Bằng link' }).check();
    await dialog.getByLabel('Vào space').selectOption({ label: SPACE });
    // Role giám sát agent của Template mẫu: người được mời vào là các agent trong space bật lên (space mở không người).
    await dialog.getByRole('checkbox', { name: 'Trưởng vận hành kho' }).first().check();
    await expectNoAxeViolations(page);
    await page.screenshot({ path: testInfo.outputPath('invite-dialog.png'), fullPage: true });
    await dialog.getByRole('button', { name: 'Tạo link mời' }).click();

    const created = page.getByRole('dialog', { name: 'Đã tạo lời mời' });
    const link = await created.getByLabel('Link mời').inputValue();
    // Token chỉ nằm sau `#`: trình duyệt không gửi nó lên server.
    expect(link).toMatch(/\/invite#[A-Za-z0-9_-]{40,}$/);
    await page.screenshot({ path: testInfo.outputPath('invite-link.png'), fullPage: true });
    await created.getByRole('button', { name: 'Xong' }).click();
    await expect(page.getByRole('region', { name: 'Lời mời đang chờ' }).getByTestId('invite-row').filter({ hasText: SPACE }))
      .toHaveCount(1);

    // Người được mời: trình duyệt khác, chưa có phiên.
    const guest = await browser.newContext();
    const invitee = await guest.newPage();
    const requests: string[] = [];
    invitee.on('request', (request) => requests.push(request.url()));
    await invitee.goto(link);
    await expect(invitee.getByTestId('invite-summary')).toContainText(`${SPACE}`);
    await expect(invitee.getByText('Vai trò: Trưởng vận hành kho')).toBeVisible();
    await expect(invitee).toHaveURL(/\/invite$/);
    await expectNoAxeViolations(invitee);
    await invitee.screenshot({ path: testInfo.outputPath('invite-page.png'), fullPage: true });
    await invitee.getByRole('link', { name: 'Tiếp tục với Google' }).click();
    await expect(invitee.getByRole('heading', { name: 'Chọn tài khoản Google (giả lập E2E)' })).toBeVisible();
    await invitee.getByLabel('Email').fill(INVITEE_EMAIL);
    await invitee.getByLabel('Tên').fill(INVITEE_NAME);
    await invitee.getByRole('button', { name: 'Tiếp tục' }).click();

    await expect(invitee.getByTestId('invite-account')).toContainText(INVITEE_EMAIL);
    await invitee.screenshot({ path: testInfo.outputPath('invite-signed-in.png'), fullPage: true });
    await invitee.getByRole('button', { name: 'Nhận lời mời' }).click();
    await expect(invitee.getByRole('button', { name: `Tài khoản: ${INVITEE_NAME}` })).toBeVisible();
    await expect(invitee.getByText('Điều phối rà soát kho').first()).toBeVisible();
    const me = await invitee.evaluate(async () => (await fetch('/api/v1/auth/me')).json());
    expect(me).toMatchObject({ auth_method: 'google', display_name: INVITEE_NAME, google_email: INVITEE_EMAIL,
      org_id: spaceId });
    const memberships = await invitee.evaluate(async () => (await fetch('/api/v1/auth/memberships')).json());
    expect(memberships.items.map((item: { org_id: string }) => item.org_id)).toEqual([spaceId]);
    await invitee.screenshot({ path: testInfo.outputPath('invitee-in-space.png'), fullPage: true });
    // Không request nào mang token trong URL.
    const token = link.split('#')[1];
    expect(requests.filter((url) => url.includes(token))).toEqual([]);
    await guest.close();

    // Link đã dùng: trình duyệt thứ ba thấy lời mời không còn dùng được.
    const late = await browser.newContext();
    const latePage = await late.newPage();
    await latePage.goto(link);
    await expect(latePage.getByTestId('invite-invalid')).toBeVisible();
    await late.close();

    // Admin thấy ai đã nhận lời mời.
    await page.reload();
    await page.getByRole('tab', { name: 'Lời mời' }).click();
    await expect(page.getByRole('region', { name: 'Gần đây (30 ngày)' }).getByTestId('invite-recent')
      .filter({ hasText: SPACE })).toContainText(`${INVITEE_NAME} đã nhận lời mời`);
    await page.screenshot({ path: testInfo.outputPath('invite-admin-recent.png'), fullPage: true });
  });

test('lời mời qua email hiện trong danh sách đang chờ và thu hồi được', { tag: ['@ns:AD-2'] }, async ({ page }) => {
  await signIn(page, ADMIN);
  await openInvites(page);
  const dialog = page.getByRole('dialog', { name: 'Mời người vào tổ chức' });
  const email = `email-${RUN}@example.test`;
  await dialog.getByLabel('Email Google của người được mời').fill(email);
  // Không vào space (có đúng một space thì form chọn sẵn nó): cần ít nhất một role trong tổ chức.
  const space = dialog.getByLabel('Vào space');
  if (await space.count()) await space.selectOption({ label: 'Không vào space nào' });
  await dialog.getByRole('button', { name: 'Gửi lời mời' }).click();
  await expect(dialog.getByRole('alert')).toHaveText('Chọn ít nhất một role, hoặc một space và role trong space.');
  await dialog.getByRole('checkbox', { name: 'Chuyên viên rà soát tồn kho' }).check();
  await dialog.getByRole('button', { name: 'Gửi lời mời' }).click();
  const created = page.getByRole('dialog', { name: 'Đã tạo lời mời' });
  await expect(created).toContainText(`Đã gửi email mời tới ${email}`);
  await created.getByRole('button', { name: 'Xong' }).click();

  const row = page.getByRole('region', { name: 'Lời mời đang chờ' }).getByTestId('invite-row').filter({ hasText: email });
  await expect(row).toHaveCount(1);
  await row.getByRole('button', { name: `Thu hồi lời mời ${email}` }).click();
  await expect(page.getByText('Đã thu hồi lời mời')).toBeVisible();
  await expect(row).toHaveCount(0);
});
