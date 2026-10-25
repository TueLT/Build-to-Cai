import { spawnSync } from 'node:child_process';
import { resolve } from 'node:path';
import type { Page } from '@playwright/test';
import { expect, t, tKey, tPattern, test } from './support/journey';
import { signIn, signOut } from './support/ux';
import { composer, newConversation, openNotifications } from './support/workspace';

/**
 * Spec 122 (C4, ST-6, ST-7): admin xem chi phí và hạn mức tháng ở Cài đặt › Sử dụng. Owner nền tảng hạ hạn mức của org
 * xuống dưới chi tiêu bằng lệnh `usage:cap` (như ở production): tin nhắn mới tới agent trên khóa nền tảng bị từ chối với
 * câu giải thích và lối thoát (khóa API riêng), admin nhận thông báo "Đã hết hạn mức" mở thẳng trang Sử dụng. Trả hạn mức
 * về mặc định thì gửi lại được. Backend scripted, Template fixture `_sample` (org `org-sample`).
 */
const ORG = 'org-sample';
const repoRoot = resolve(__dirname, '../..');

function ownerSetsCap(...args: string[]) {
  const env = { ...process.env, CAI_ENV: 'test',
    CAI_ADMIN_DATABASE_URL: process.env.CAI_E2E_DATABASE_URL ?? 'postgresql://cai:cai-local-only@127.0.0.1:5433/cai_e2e' };
  delete env.VIRTUAL_ENV;
  const result = spawnSync('uv', ['run', '--directory', 'backend', 'python', '-m', 'task_services.usage_admin', 'cap',
    '--org', ORG, ...args], { cwd: repoRoot, env, encoding: 'utf8' });
  expect(result.status, `${result.stdout}\n${result.stderr}`).toBe(0);
  return result.stdout;
}

async function managerAsks(page: Page, text: string) {
  await newConversation(page, 'sample-orchestrator');
  await composer(page).fill(text);
  await composer(page).press('Enter');
}

test('hết hạn mức tháng: tin nhắn mới bị dừng có giải thích, admin được báo và xem chi phí',
  { tag: ['@goal:C4', '@goal:J5', '@ns:ST-6', '@ns:ST-7'] }, async ({ page }) => {
    await signIn(page, 'user-sample-admin');
    await page.goto('/settings/usage');
    const limit = page.getByRole('region', { name: t('Sử dụng') });
    await expect(limit.getByText(t('Trong hạn mức'))).toBeVisible();
    await expect(limit.getByRole('progressbar', { name: t('Hạn mức tháng đã dùng') })).toBeVisible();
    await expect(limit.getByText(tPattern('Hạn mức {{cap}} mỗi tháng trên khóa của nền tảng; quản trị viên nhận thông báo khi dùng tới {{percent}}% và 100%.',
      { cap: /.*10.*/ }))).toBeVisible();
    await expect(page.getByRole('region', { name: tKey('settings.usage.byModel') })).toBeVisible();
    await page.screenshot({ path: 'test-results/usage-1-ok.png', fullPage: true });

    expect(ownerSetsCap('--usd', '0')).toContain('reached');
    // Trả hạn mức về mặc định cả khi một bước hỏng: hạn mức 0 còn lại chặn mọi test sau trên cùng DB E2E.
    try {
      await signOut(page);
      await signIn(page, 'user-sample-manager');
      await managerAsks(page, 'Tóm tắt tồn kho tuần này (USAGE-CAP-E2E)');
      // Câu giải thích kèm lối thoát (khóa API riêng ở Cài đặt › Nhà cung cấp model).
      await expect(page.getByText(tKey('apiError.usage_cap_reached')).first()).toBeVisible();
      await page.screenshot({ path: 'test-results/usage-2-rejected.png', fullPage: true });

      await signOut(page);
      await signIn(page, 'user-sample-admin');
      const panel = await openNotifications(page);
      const alert = panel.getByRole('button').filter({ hasText: t('Đã hết hạn mức sử dụng') }).first();
      await expect(alert).toBeVisible();
      await page.screenshot({ path: 'test-results/usage-3-notified.png', fullPage: true });
      await alert.click();
      await expect(page).toHaveURL(/\/settings\/usage$/);
      await expect(limit.getByText(t('Đã hết hạn mức'), { exact: true })).toBeVisible();
      await expect(limit.getByText(tPattern('Đã hết hạn mức tháng này: yêu cầu mới tạm dừng. Việc đang chạy được làm tiếp thêm tối đa {{grace}} rồi dừng. Thêm khóa API riêng để tiếp tục ngay.'))).toBeVisible();
      await expect(limit.getByRole('progressbar', { name: t('Hạn mức tháng đã dùng') })).toHaveAttribute('aria-valuenow', '100');
      await expect(limit.getByRole('link', { name: t('Thêm khóa API') })).toHaveAttribute('href', '/settings/providers');
      await page.screenshot({ path: 'test-results/usage-4-reached.png', fullPage: true });
    } finally {
      ownerSetsCap('--default');
    }
    await page.reload();
    await expect(page.getByRole('region', { name: t('Sử dụng') }).getByText(t('Trong hạn mức'))).toBeVisible();
    await signOut(page);
    await signIn(page, 'user-sample-manager');
    await managerAsks(page, 'Tóm tắt tồn kho tuần này (USAGE-CAP-E2E-2)');
    await expect(page).toHaveURL(/\/conversations\/(?!new)[^/]+$/);
    await expect(page.getByText(tKey('apiError.usage_cap_reached'))).toHaveCount(0);
  });
