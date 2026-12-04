import { expect, test } from '@playwright/test';
import { signIn } from './support/ux';

const ADMIN = 'user-sample-admin';  // org-sample (org gốc), chạy `_sample`, có role.manage và space.manage

/**
 * Hành trình thư viện Template (Spec 162): admin org gốc mở Thư viện ở thanh bên, tìm và lọc danh mục, xem chi tiết mục
 * `content_team` (danh mục test, `CAI_TEMPLATE_CATALOG_DIRS`), thêm vào tổ chức (xem trước rồi thêm), thấy thẻ "Đã thêm",
 * rồi từ Template vừa thêm mở form Mở space điền sẵn Template và mở Template trong trang Template.
 */
test('thư viện: tìm, xem chi tiết, thêm vào tổ chức, mở space và sửa trong Template', { tag: ['@goal:H2', '@ns:TP-2'] }, async ({ page }, testInfo) => {
  await signIn(page, ADMIN);
  await page.getByRole('navigation', { name: 'Điều hướng chính' }).getByRole('button', { name: 'Thư viện' }).click();
  await expect(page).toHaveURL(/\/library$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Thư viện Template' })).toBeVisible();

  const catalog = page.getByRole('region', { name: 'Danh mục cAI' });
  for (const title of [
    'Khởi đầu với trợ lý quản trị',
    'Đội nội dung (test)',
    'Vận hành mẫu (test)',
    'Quản lý đội xe (mẫu Green SM)',
  ]) {
    await expect(catalog.getByRole('listitem', { name: title })).toBeVisible();
  }
  await expect(catalog.getByRole('listitem', { name: 'Vận hành mẫu (test)' })).toContainText('Mẫu');
  const own = page.getByRole('region', { name: 'Template của tổ chức' });
  await expect(own.getByText('Tổ chức đang chạy')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('library-list.png'), fullPage: true });

  // Tìm không dấu, lọc theo loại, bỏ lọc.
  const search = page.getByPlaceholder('Tìm theo tên hoặc mô tả');
  await search.fill('noi dung');
  await expect(catalog.getByRole('listitem')).toHaveCount(1);
  await search.fill('');
  await page.getByRole('radiogroup', { name: 'Lọc theo loại' }).getByRole('radio', { name: /Vận hành/ }).click();
  await expect(catalog.getByRole('listitem')).toHaveCount(2);
  await expect(catalog.getByRole('listitem', { name: 'Vận hành mẫu (test)' })).toBeVisible();
  await expect(catalog.getByRole('listitem', { name: 'Quản lý đội xe (mẫu Green SM)' })).toBeVisible();
  await page.getByRole('radiogroup', { name: 'Lọc theo loại' }).getByRole('radio', { name: /Tất cả/ }).click();

  // Trang chi tiết: đội agent, kỹ năng; không có người.
  await catalog.getByRole('listitem', { name: 'Đội nội dung (test)' }).getByRole('button').click();
  await expect(page).toHaveURL(/\/library\/catalog\/content_team$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Đội nội dung (test)' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Đội agent' })).toContainText('Biên tập nội dung');
  await expect(page.getByRole('region', { name: 'Kỹ năng' })).toContainText('Bắt đầu');
  await expect(page.getByText('1 agent · 1 kỹ năng · 0 việc tự chạy · 0 ứng dụng')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('library-detail.png'), fullPage: true });

  // Thêm: xem trước (Template mới) rồi thêm thành v1 → trang Template của tổ chức.
  await page.getByRole('button', { name: 'Thêm vào tổ chức' }).click();
  const dialog = page.getByRole('dialog', { name: 'Thêm vào tổ chức' });
  await expect(dialog.getByText('Template mới', { exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('library-add.png') });
  await dialog.getByRole('button', { name: 'Thêm thành v1' }).click();
  await expect(page).toHaveURL(/\/library\/templates\/content_team$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Đội nội dung (test)' })).toBeVisible();
  await expect(page.getByText('Thêm từ danh mục')).toBeVisible();

  // Danh mục biết mục đã thêm.
  await page.getByRole('link', { name: 'Thư viện' }).click();
  await expect(catalog.getByRole('listitem', { name: 'Đội nội dung (test)' })).toContainText('Đã thêm · v1');

  // Mở space từ Template vừa thêm: tab Spaces mở sẵn form với Template đó.
  await own.getByRole('listitem', { name: 'Đội nội dung (test)' }).getByRole('button').click();
  await page.getByRole('button', { name: 'Mở space' }).click();
  await expect(page).toHaveURL(/\/admin$/);
  const form = page.getByRole('dialog', { name: 'Mở space mới' });
  await expect(form).toContainText('Đội nội dung (test)');
  await form.getByRole('button', { name: 'Hủy' }).click();

  // Sửa trong Template: trang Template mở đúng Template org giữ (không phải Template đang chạy).
  await page.goto('/library/templates/content_team');
  await page.getByRole('button', { name: 'Sửa trong Template' }).click();
  await expect(page).toHaveURL(/\/template$/);
  await expect(page.getByRole('button', { name: 'Chọn Template để sửa' })).toContainText('Đội nội dung (test)');
  await expect(page.getByText('Org không dùng Template này')).toBeVisible();
});

/**
 * Chọn Template khi tự tạo tổ chức (Spec 162 §3, ON-6). Màn `/signup` chỉ mở sau đăng nhập Google (cookie ký bằng khóa
 * phiên, E2E không có Google thật) nên API tự đăng ký được giả ở trình duyệt; backend có test DB riêng
 * (`test_self_signup.py`).
 */
test('tự tạo tổ chức: chọn Template khởi đầu', { tag: ['@goal:H2', '@ns:ON-6'] }, async ({ page }, testInfo) => {
  const templates = [
    { entry_id: 'starter', category: 'general', agents: 1, skills: 5,
      title: { vi: 'Khởi đầu với trợ lý quản trị', en: 'Start with an admin assistant' },
      summary: { vi: 'Trợ lý quản trị cùng bạn dựng role, người, agent và kỹ năng.', en: 'An admin assistant.' } },
    { entry_id: 'content_team', category: 'marketing', agents: 1, skills: 1,
      title: { vi: 'Đội nội dung (test)', en: 'Content team (test)' },
      summary: { vi: 'Biên tập viên AI lên dàn ý và viết nháp.', en: 'An AI editor.' } },
  ];
  let sent: Record<string, unknown> | null = null;
  await page.route('**/api/v1/auth/signup', (route) => route.fulfill({
    json: { email: 'lan@example.test', display_name: 'Lan', available: true, templates },
  }));
  await page.route('**/api/v1/auth/signup/orgs', (route) => {
    sent = route.request().postDataJSON() as Record<string, unknown>;
    return route.fulfill({ status: 201, json: { org_id: 'org-tiem-noi-dung', next: '/login?signup=done' } });
  });

  await page.goto('/signup');
  const group = page.getByRole('radiogroup', { name: 'Bắt đầu với' });
  await expect(group.getByRole('radio', { name: /Khởi đầu với trợ lý quản trị/ })).toBeChecked();
  await expect(group).toContainText('1 agent · 5 kỹ năng');
  await group.getByRole('radio', { name: /Đội nội dung/ }).check();
  await page.getByLabel('Tên tổ chức').fill('Tiệm Nội Dung');
  await page.screenshot({ path: testInfo.outputPath('signup-templates.png'), fullPage: true });
  await page.getByRole('button', { name: 'Tạo tổ chức' }).click();
  await expect(page).toHaveURL(/\/login/);
  expect(sent).toEqual({ org_name: 'Tiệm Nội Dung', display_name: 'Lan', template: 'content_team' });
});

/**
 * Quy ước của Template trong danh mục (TP-4, `docs/guides/template-guide.md`), phần người dùng thấy trước khi thêm: agent có
 * việc đầu tiên nên thử (cũng là gợi ý ở hội thoại trống, `ux-onboarding.spec.ts`), việc tự chạy ghi rõ bắt đầu tắt (cơ chế
 * ở `routines-v2.spec.ts`, RT-6). `test_library_catalog` chặn mục danh mục có agent không có gợi ý nào.
 */
test('thư viện: việc đầu tiên nên thử và việc tự chạy bắt đầu tắt', { tag: ['@goal:H2', '@ns:TP-4'] }, async ({ page }, testInfo) => {
  await signIn(page, ADMIN);
  await page.goto('/library/catalog/starter');
  await expect(page.getByRole('heading', { level: 1, name: 'Khởi đầu với trợ lý quản trị' })).toBeVisible();
  const team = page.getByRole('region', { name: 'Đội agent' });
  await expect(team.getByRole('heading', { name: 'Việc đầu tiên nên thử' })).toBeVisible();
  await expect(team).toContainText('Dựng tổ chức của tôi từ đầu');
  await expect(page.getByRole('region', { name: 'Việc tự chạy' })).toContainText('Không có.');
  await page.screenshot({ path: testInfo.outputPath('library-first-tasks.png') });

  await page.goto('/library/catalog/ops_sample');
  await expect(page.getByRole('heading', { level: 1, name: 'Vận hành mẫu (test)' })).toBeVisible();
  const routines = page.getByRole('region', { name: 'Việc tự chạy' });
  await expect(routines).toContainText('Việc tự chạy của Template bắt đầu tắt khi thêm vào tổ chức; chỉ chạy khi bạn bật.');
  await expect(routines.getByText('Bắt đầu tắt', { exact: true })).toHaveCount(2);
  await routines.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('library-routines-start-off.png') });
});
