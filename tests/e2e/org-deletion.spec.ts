import AxeBuilder from '@axe-core/playwright';
import { spawnSync } from 'node:child_process';
import { readFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import type { Page } from '@playwright/test';
import { expect, t, tKey, tPattern, test } from './support/journey';
import { openNotifications } from './support/workspace';

/**
 * Hành trình J6 (plan production 21/10/2026, Spec 113): một khách mới tạo tổ chức, xuất toàn bộ dữ liệu, tải file zip, lên
 * lịch xóa tổ chức (gõ tên để xác nhận), hủy, lên lịch lại. Người vận hành dời lịch về bây giờ bằng `org:deletion expedite`
 * (như khi khách yêu cầu xóa ngay); job xóa của worker E2E xóa cả tenant. Phiên cũ hết hiệu lực, đăng nhập lại bằng cùng
 * tài khoản Google thì về màn tạo tổ chức: tổ chức không còn.
 *
 * Tổ chức riêng mỗi lần chạy (không xóa `org-sample` mà test khác dùng). Mọi dòng, blob, checkpoint của tenant bị xóa và
 * tenant khác không đổi: `backend/tests/integration/test_org_deletion.py`.
 *
 * Chữ giao diện qua `t()`/`tKey()`/`tPattern()` (journey.ts) để chạy cả bốn project của `npm run test:e2e:journeys`;
 * trang của Google giả và thông báo do server viết (`org.deletion_*` trong backend/harness/runtime/messages.py, chỉ có
 * tiếng Việt) giữ nguyên chữ.
 */
const RUN = Date.now().toString(36);
const EMAIL = `j6-${RUN}@example.test`;
const NAME = 'Trần Văn Rời Đi';
const ORG_NAME = `Cửa hàng J6 ${RUN}`;
const ORG = `org-cua-hang-j6-${RUN}`;
const repoRoot = resolve(__dirname, '../..');
const INTRO = 'Xóa vĩnh viễn tổ chức {{name}} và mọi space: hội thoại, công việc, agent, Template, file, bộ nhớ và nhật ký audit. Mọi người bị đăng xuất và mất quyền vào tổ chức; kết nối với Google, Meta và các dịch vụ khác bị thu hồi. Bạn có {{days}} ngày để hủy. Hãy tạo bản xuất ở trên trước nếu cần giữ dữ liệu.';

async function expectNoAxeViolations(page: Page, scope?: string) {
  const axe = new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']);
  const scan = await (scope ? axe.include(scope) : axe).analyze();
  expect(scan.violations.map((violation) => violation.id)).toEqual([]);
}

async function signInWithGoogle(page: Page): Promise<void> {
  await page.goto('/login');
  await page.getByRole('link', { name: t('Đăng nhập bằng Google') }).click();
  await page.getByLabel('Email').fill(EMAIL);
  await page.getByLabel('Tên').fill(NAME);
  await page.getByRole('button', { name: 'Tiếp tục' }).click();
}

function operator(...args: string[]) {
  const env = { ...process.env, CAI_ENV: 'test',
    CAI_ADMIN_DATABASE_URL: process.env.CAI_E2E_DATABASE_URL ?? 'postgresql://cai:cai-local-only@127.0.0.1:5433/cai_e2e' };
  delete env.VIRTUAL_ENV;
  const result = spawnSync('uv', ['run', '--directory', 'backend', 'python', '-m', 'task_services.org_deletion_admin',
    ...args], { cwd: repoRoot, env, encoding: 'utf8' });
  expect(result.status, `${result.stdout}\n${result.stderr}`).toBe(0);
  return result.stdout;
}

test('J6: xuất dữ liệu tổ chức, lên lịch xóa, hủy, lên lịch lại, job xóa cả tổ chức @goal:J6',
  { tag: ['@goal:B6', '@ns:DA-2', '@ns:AV-10'] }, async ({ page }, testInfo) => {
    test.setTimeout(180_000);

    // Khách mới: Google → tạo tổ chức với Template khởi đầu → cho phép Calendar.
    await signInWithGoogle(page);
    await expect(page).toHaveURL(/\/signup$/);
    const form = page.getByRole('form', { name: tKey('auth.signup.title') });
    await form.getByLabel(t('Tên tổ chức')).fill(ORG_NAME);
    await form.getByRole('button', { name: tKey('auth.signup.submit') }).click();
    await page.getByRole('link', { name: /^Cho phép bằng / }).first().click();
    await expect(page).toHaveURL(/\/overview/);

    // Xuất và tải toàn bộ dữ liệu.
    await page.goto('/settings/data');
    const exports = page.getByRole('region', { name: t('Xuất dữ liệu của tổ chức') });
    await exports.getByRole('button', { name: t('Tạo bản xuất') }).click();
    const ready = exports.getByRole('list', { name: t('Các bản xuất gần đây') }).getByRole('listitem').first();
    await expect(ready.getByText(t('Sẵn sàng'))).toBeVisible({ timeout: 60_000 });
    const downloading = page.waitForEvent('download');
    await ready.getByRole('button', { name: t('Tải về') }).click();
    const download = await downloading;
    expect(download.suggestedFilename()).toContain(`j6-${RUN}`);
    const archive = await readFile(await download.path());
    expect(archive.subarray(0, 2).toString()).toBe('PK');
    expect(archive.includes('manifest.json')).toBe(true);

    // Lên lịch xóa: tên sai thì nút xác nhận tắt; gõ đúng tên thì lên lịch.
    const deletion = page.getByRole('region', { name: t('Xóa tổ chức') });
    await expect(deletion.getByText(tPattern(INTRO, { name: ORG_NAME }))).toBeVisible();
    await expect(deletion.getByText(t('Những gì còn lại sau khi xóa'))).toBeVisible();
    await deletion.getByRole('button', { name: t('Xóa tổ chức…') }).click();
    let dialog = page.getByRole('dialog', { name: t('Xóa tổ chức {{name}}?', { name: ORG_NAME }) });
    const confirmName = dialog.getByLabel(t('Gõ {{name}} để xác nhận', { name: ORG_NAME }));
    await confirmName.fill(ORG_NAME.toUpperCase());
    await expect(dialog.getByRole('button', { name: t('Lên lịch xóa') })).toBeDisabled();
    await confirmName.fill(ORG_NAME);
    // Chỉ quét hộp thoại: toast "Đã bắt đầu xuất" của bước trên có thể đang mờ dần (120 ms) đúng lúc quét, axe đọc chữ
    // đang mờ thành tương phản thấp (en-phone, 23/10).
    await expectNoAxeViolations(page, '[role="dialog"]');
    await page.screenshot({ path: testInfo.outputPath('org-deletion-dialog.png'), fullPage: true });
    await dialog.getByRole('button', { name: t('Lên lịch xóa') }).click();
    await expect(page.getByText(tPattern('Đã lên lịch xóa tổ chức vào {{when}}.', {}, { start: true }))).toBeVisible();
    await expect(deletion.getByText(tPattern('Tổ chức sẽ bị xóa vĩnh viễn vào {{when}}.', {}, { start: true }))).toBeVisible();
    await expect(deletion.getByText(tPattern('Lên lịch bởi {{name}} lúc {{when}}. Mọi thành viên đã nhận thông báo.', { name: NAME })))
      .toBeVisible();
    await deletion.getByRole('button', { name: t('Hủy lịch xóa') }).scrollIntoViewIfNeeded();
    await expectNoAxeViolations(page);
    await page.screenshot({ path: testInfo.outputPath('org-deletion-scheduled.png'), fullPage: true });

    // Thành viên nhận thông báo (chữ của server, tiếng Việt); bấm vào mở Cài đặt › Dữ liệu.
    await page.goto('/workspace');
    let notifications = await openNotifications(page);
    await notifications.getByRole('button', { name: /Tổ chức sẽ bị xóa vĩnh viễn vào/ }).first().click();
    await expect(page).toHaveURL(/\/settings\/data$/);

    // Hủy rồi lên lịch lại.
    await deletion.getByRole('button', { name: t('Hủy lịch xóa') }).click();
    await expect(page.getByText(t('Đã hủy lịch xóa. Tổ chức được giữ nguyên.'))).toBeVisible();
    await expect(deletion.getByRole('button', { name: t('Xóa tổ chức…') })).toBeVisible();
    notifications = await openNotifications(page);
    await expect(notifications.getByRole('button', { name: /Lịch xóa tổ chức đã được hủy/ }).first()).toBeVisible();
    await page.keyboard.press('Escape');
    await deletion.getByRole('button', { name: t('Xóa tổ chức…') }).click();
    dialog = page.getByRole('dialog', { name: t('Xóa tổ chức {{name}}?', { name: ORG_NAME }) });
    await dialog.getByLabel(t('Gõ {{name}} để xác nhận', { name: ORG_NAME })).fill(` ${ORG_NAME} `);
    await dialog.getByRole('button', { name: t('Lên lịch xóa') }).click();
    await expect(deletion.getByText(tPattern('Tổ chức sẽ bị xóa vĩnh viễn vào {{when}}.', {}, { start: true }))).toBeVisible();

    // Người vận hành dời lịch về bây giờ; job xóa của worker chạy ở vòng kế tiếp.
    expect(operator('list')).toContain(ORG);
    operator('expedite', '--org', ORG);
    // `list` chỉ còn hiện lịch khi đang chờ/đang xóa (hoặc đã xóa nhưng còn chờ thu hồi token connector).
    const state = () => {
      const rows = JSON.parse(operator('list', '--json')) as Array<{ org_id: string; status: string }>;
      return rows.find((row) => row.org_id === ORG)?.status ?? 'gone';
    };
    await expect.poll(state, { timeout: 90_000, intervals: [1_000] }).toMatch(/^(gone|purged)$/);

    // Phiên cũ hết hiệu lực; đăng nhập lại bằng cùng Google thì tổ chức không còn.
    await page.reload();
    await expect(page).toHaveURL(/\/login/);
    await signInWithGoogle(page);
    await expect(page).toHaveURL(/\/signup$/);
    await expect(page.getByRole('form', { name: tKey('auth.signup.title') })).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath('org-deletion-after-purge.png'), fullPage: true });
  });
