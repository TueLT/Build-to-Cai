import AxeBuilder from '@axe-core/playwright';
import { spawnSync } from 'node:child_process';
import { readFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import { openNotifications } from './support/workspace';

/**
 * Hành trình J6 (plan production 21/10/2026, Spec 113): một khách mới tạo tổ chức, xuất toàn bộ dữ liệu, tải file zip, lên
 * lịch xóa tổ chức (gõ tên để xác nhận), hủy, lên lịch lại. Người vận hành dời lịch về bây giờ bằng `org:deletion expedite`
 * (như khi khách yêu cầu xóa ngay); job xóa của worker E2E xóa cả tenant. Phiên cũ hết hiệu lực, đăng nhập lại bằng cùng
 * tài khoản Google thì về màn tạo tổ chức: tổ chức không còn.
 *
 * Tổ chức riêng mỗi lần chạy (không xóa `org-sample` mà test khác dùng). Mọi dòng, blob, checkpoint của tenant bị xóa và
 * tenant khác không đổi: `backend/tests/integration/test_org_deletion.py`.
 */
const RUN = Date.now().toString(36);
const EMAIL = `j6-${RUN}@example.test`;
const NAME = 'Trần Văn Rời Đi';
const ORG_NAME = `Cửa hàng J6 ${RUN}`;
const ORG = `org-cua-hang-j6-${RUN}`;
const repoRoot = resolve(__dirname, '../..');

async function expectNoAxeViolations(page: Page) {
  const scan = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']).analyze();
  expect(scan.violations.map((violation) => violation.id)).toEqual([]);
}

async function signInWithGoogle(page: Page): Promise<void> {
  await page.goto('/login');
  await page.getByRole('link', { name: 'Đăng nhập bằng Google' }).click();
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
    const form = page.getByRole('form', { name: 'Tạo tổ chức' });
    await form.getByLabel('Tên tổ chức').fill(ORG_NAME);
    await form.getByRole('button', { name: 'Tạo tổ chức' }).click();
    await page.getByRole('link', { name: /^Cho phép bằng / }).first().click();
    await expect(page).toHaveURL(/\/overview/);

    // Xuất và tải toàn bộ dữ liệu.
    await page.goto('/settings/data');
    const exports = page.getByRole('region', { name: 'Xuất dữ liệu của tổ chức' });
    await exports.getByRole('button', { name: 'Tạo bản xuất' }).click();
    const ready = exports.getByRole('list', { name: 'Các bản xuất gần đây' }).getByRole('listitem').first();
    await expect(ready.getByText('Sẵn sàng')).toBeVisible({ timeout: 60_000 });
    const downloading = page.waitForEvent('download');
    await ready.getByRole('button', { name: 'Tải về' }).click();
    const download = await downloading;
    expect(download.suggestedFilename()).toContain(`j6-${RUN}`);
    const archive = await readFile(await download.path());
    expect(archive.subarray(0, 2).toString()).toBe('PK');
    expect(archive.includes('manifest.json')).toBe(true);

    // Lên lịch xóa: tên sai thì nút xác nhận tắt; gõ đúng tên thì lên lịch.
    const deletion = page.getByRole('region', { name: 'Xóa tổ chức' });
    await expect(deletion.getByText(new RegExp(`Xóa vĩnh viễn tổ chức ${ORG_NAME}`))).toBeVisible();
    await expect(deletion.getByText('Những gì còn lại sau khi xóa')).toBeVisible();
    await deletion.getByRole('button', { name: 'Xóa tổ chức…' }).click();
    let dialog = page.getByRole('dialog', { name: `Xóa tổ chức ${ORG_NAME}?` });
    const confirmName = dialog.getByLabel(`Gõ ${ORG_NAME} để xác nhận`);
    await confirmName.fill(ORG_NAME.toUpperCase());
    await expect(dialog.getByRole('button', { name: 'Lên lịch xóa' })).toBeDisabled();
    await confirmName.fill(ORG_NAME);
    await expectNoAxeViolations(page);
    await page.screenshot({ path: testInfo.outputPath('org-deletion-dialog.png'), fullPage: true });
    await dialog.getByRole('button', { name: 'Lên lịch xóa' }).click();
    await expect(page.getByText(/^Đã lên lịch xóa tổ chức vào /)).toBeVisible();
    await expect(deletion.getByText(/^Tổ chức sẽ bị xóa vĩnh viễn vào /)).toBeVisible();
    await expect(deletion.getByText(new RegExp(`Lên lịch bởi ${NAME} lúc `))).toBeVisible();
    await deletion.getByRole('button', { name: 'Hủy lịch xóa' }).scrollIntoViewIfNeeded();
    await expectNoAxeViolations(page);
    await page.screenshot({ path: testInfo.outputPath('org-deletion-scheduled.png'), fullPage: true });

    // Thành viên nhận thông báo; bấm vào mở Cài đặt › Dữ liệu.
    await page.goto('/workspace');
    let notifications = await openNotifications(page);
    await notifications.getByRole('button', { name: /Tổ chức sẽ bị xóa vĩnh viễn vào/ }).first().click();
    await expect(page).toHaveURL(/\/settings\/data$/);

    // Hủy rồi lên lịch lại.
    await deletion.getByRole('button', { name: 'Hủy lịch xóa' }).click();
    await expect(page.getByText('Đã hủy lịch xóa. Tổ chức được giữ nguyên.')).toBeVisible();
    await expect(deletion.getByRole('button', { name: 'Xóa tổ chức…' })).toBeVisible();
    notifications = await openNotifications(page);
    await expect(notifications.getByRole('button', { name: /Lịch xóa tổ chức đã được hủy/ }).first()).toBeVisible();
    await page.keyboard.press('Escape');
    await deletion.getByRole('button', { name: 'Xóa tổ chức…' }).click();
    dialog = page.getByRole('dialog', { name: `Xóa tổ chức ${ORG_NAME}?` });
    await dialog.getByLabel(`Gõ ${ORG_NAME} để xác nhận`).fill(` ${ORG_NAME} `);
    await dialog.getByRole('button', { name: 'Lên lịch xóa' }).click();
    await expect(deletion.getByText(/^Tổ chức sẽ bị xóa vĩnh viễn vào /)).toBeVisible();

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
    await expect(page.getByRole('form', { name: 'Tạo tổ chức' })).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath('org-deletion-after-purge.png'), fullPage: true });
  });
