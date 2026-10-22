import AxeBuilder from '@axe-core/playwright';
import { readFile } from 'node:fs/promises';
import { expect, test, type Page } from '@playwright/test';
import { signIn } from './support/ux';
import { openNotifications } from './support/workspace';

/**
 * Spec 113: chủ org gốc tạo bản xuất toàn bộ dữ liệu của tổ chức ở Cài đặt › Dữ liệu; worker E2E tạo archive thật trong kho
 * blob local, người yêu cầu nhận thông báo và tải file zip. Tab Audit của Quản trị tải audit theo bộ lọc (CSV/JSONL).
 * Nội dung archive (đủ bảng, không secret, không tenant khác) kiểm ở `backend/tests/integration/test_org_export.py`.
 */
async function expectNoAxeViolations(page: Page) {
  const scan = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']).analyze();
  expect(scan.violations.map((violation) => violation.id)).toEqual([]);
}

test('xuất toàn bộ dữ liệu của tổ chức, nhận thông báo và tải file zip', { tag: ['@goal:B6', '@ns:DA-1'] }, async ({ page }, testInfo) => {
  await signIn(page, 'user-sample-admin');
  await page.goto('/settings/data');
  const section = page.getByRole('region', { name: 'Xuất dữ liệu của tổ chức' });
  await expect(section.getByText(/không chứa khóa API, mã đăng nhập hay mật khẩu/)).toBeVisible();
  await section.getByRole('button', { name: 'Tạo bản xuất' }).click();
  await expect(page.getByText(/Đã bắt đầu tạo bản xuất/)).toBeVisible();

  const row = section.getByRole('list', { name: 'Các bản xuất gần đây' }).getByRole('listitem').first();
  await expect(row.getByText('Sẵn sàng')).toBeVisible({ timeout: 60_000 });
  await expect(row).toContainText(/\d+(\.\d)? (KB|MB) · tải được đến/);
  await expect(section.getByRole('button', { name: 'Tạo bản xuất' })).toBeEnabled();
  await expectNoAxeViolations(page);
  await page.screenshot({ path: testInfo.outputPath('settings-data-ready.png'), fullPage: true });

  const downloading = page.waitForEvent('download');
  await row.getByRole('button', { name: 'Tải về' }).click();
  const download = await downloading;
  expect(download.suggestedFilename()).toMatch(/^cai-export-[a-z0-9-]+-\d{8}\.zip$/);
  const archive = await readFile(await download.path());
  expect(archive.subarray(0, 2).toString()).toBe('PK');
  expect(archive.includes('manifest.json')).toBe(true);
  expect(archive.includes('tables/orgs.jsonl')).toBe(true);

  // Người yêu cầu có thông báo; bấm vào mở lại Cài đặt › Dữ liệu.
  await page.goto('/workspace');
  const notifications = await openNotifications(page);
  await notifications.getByRole('button', { name: /^Bản xuất dữ liệu đã sẵn sàng: / }).first().click();
  await expect(page).toHaveURL(/\/settings\/data$/);
});

test('xuất nhật ký audit theo bộ lọc của tab Audit', { tag: ['@goal:B6', '@ns:AD-14'] }, async ({ page }, testInfo) => {
  await signIn(page, 'user-sample-admin');
  await page.goto('/admin');
  await page.getByRole('tab', { name: 'Audit' }).click();
  await page.getByLabel('Action').fill('admin.view');
  await page.getByRole('button', { name: 'Tìm', exact: true }).click();
  await expect(page.getByRole('table', { name: 'Audit' })).toContainText('admin.view');
  await page.getByRole('button', { name: 'Xuất', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'Xuất nhật ký audit' });
  await expect(dialog).toBeVisible();
  await expectNoAxeViolations(page);
  await page.screenshot({ path: testInfo.outputPath('audit-export-dialog.png'), fullPage: true });

  const downloading = page.waitForEvent('download');
  await dialog.getByRole('button', { name: 'Tải về' }).click();
  const download = await downloading;
  expect(download.suggestedFilename()).toMatch(/\.csv$/);
  const lines = (await readFile(await download.path(), 'utf8')).replace(/^﻿/, '').trim().split(/\r?\n/);
  expect(lines[0]).toContain('created_at');
  expect(lines.length).toBeGreaterThan(1);
  expect(lines.slice(1).every((line) => line.includes('admin.view'))).toBe(true);
  await expect(page.getByText(/^Đã tải cai-audit-/)).toBeVisible();
});
