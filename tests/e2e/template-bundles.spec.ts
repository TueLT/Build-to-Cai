import { mkdtemp, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { expect, test, type Locator, type Page } from '@playwright/test';

const ADMIN_A = 'user-sample-admin';  // org-sample, chạy `_sample`, có space.manage
const ADMIN_B = 'user-b-admin';       // org-sample-b, chạy `_sample_b`
const ZIP = 'Chọn file .zip hoặc kéo thả vào đây';
const SKILL_FILE = 'Chọn file .zip hoặc SKILL.md, hoặc kéo thả vào đây';

// Kỹ năng theo chuẩn Agent Skills (một file SKILL.md), không có trong Template nào của fixture.
const STANDARD_SKILL = `---
name: report-writer
description: Viết báo cáo tuần ngắn gọn từ số liệu đã có.
---

# Viết báo cáo tuần

1. Tóm tắt ba điểm chính.
2. Ghi rõ nguồn số liệu.
`;

/** Đăng nhập bằng người mẫu; chờ menu tài khoản ở chân thanh bên (workspace đã mount). */
async function loginAs(page: Page, principalId: string): Promise<void> {
  await page.goto('/');
  await page.getByRole('button', { name: 'Chọn người dùng mẫu' }).click();
  await page.locator(`[role="option"][data-value="${principalId}"]`).click();
  await page.getByRole('button', { name: 'Vào bằng người mẫu' }).click();
  await expect(page.getByRole('button', { name: /^Tài khoản:/ })).toBeVisible();
}

// Thư mục file tải về/tải lên: đường dẫn chỉ có ASCII (setInputFiles của Playwright không đưa được file nằm dưới
// đường dẫn có dấu, như thư mục kết quả đặt theo tên test tiếng Việt).
let workDir = '';
test.beforeAll(async () => { workDir = await mkdtemp(join(tmpdir(), 'cai-j7-')); });

/** Bấm nút tải và lưu file với đúng tên server đặt (setInputFiles dùng tên file này khi tải lên lại). */
async function download(page: Page, button: Locator): Promise<{ path: string; name: string }> {
  const [file] = await Promise.all([page.waitForEvent('download'), button.click()]);
  const name = file.suggestedFilename();
  const path = join(workDir, name);
  await file.saveAs(path);
  return { path, name };
}

/** Mở mọi nhóm đang gập trong cột trái của Template editor. */
async function openNavGroups(page: Page): Promise<Locator> {
  const nav = page.getByRole('navigation', { name: 'Các mục cấu hình' });
  const closed = nav.locator('button.nav-group-title[aria-expanded="false"]');
  while (await closed.count()) await closed.first().click();
  return nav;
}

/**
 * Hành trình J7 (Spec 160, 161, ADR 030): admin org-sample xuất Template, kỹ năng và space; admin org-sample-b nhập
 * Template (nhập lại thì "Không đổi"), nhập một kỹ năng chuẩn Agent Skills, và thấy lỗi khi kỹ năng cần tool Template
 * không có; admin org-sample nhập gói space thành Template bản sao rồi mở form space đã điền sẵn.
 * File chạy cuối (tên bắt đầu bằng "t") vì mở thêm space trong org-sample.
 */
test('xuất Template, kỹ năng, space ở một org rồi nhập ở org khác', { tag: ['@goal:J7', '@ns:TP-1', '@ns:SK-5'] }, async ({ browser }) => {
  const a = await (await browser.newContext()).newPage();
  await loginAs(a, ADMIN_A);
  await a.goto('/template');
  const template = await download(a, a.getByRole('button', { name: 'Xuất', exact: true }));
  expect(template.name).toMatch(/^_sample-v\d+\.zip$/);
  await expect(a.getByText(`Đã tải ${template.name}.`)).toBeVisible();

  const navA = await openNavGroups(a);
  await navA.getByRole('button', { name: /Rà soát tồn kho/ }).first().click();
  const skill = await download(a, a.getByRole('button', { name: 'Xuất kỹ năng' }));
  expect(skill.name).toBe('stock-review.zip');

  // org-sample-b nhập Template: Template mới v1, picker chuyển sang Template vừa nhập (org không chạy nó).
  const b = await (await browser.newContext()).newPage();
  await loginAs(b, ADMIN_B);
  await b.goto('/template');
  await b.getByRole('button', { name: 'Nhập', exact: true }).click();
  let dialog = b.getByRole('dialog', { name: 'Nhập Template' });
  await dialog.getByLabel(ZIP).setInputFiles(template.path);
  await expect(dialog.getByText('Template mới', { exact: true })).toBeVisible();
  await dialog.getByRole('button', { name: 'Nhập thành v1' }).click();
  await expect(b.getByText(/Đã nhập Template .* v1\./)).toBeVisible();
  await expect(b.getByText('Org không dùng Template này').first()).toBeVisible();

  // Nhập lại đúng gói đó: không có gì thay đổi, nút nhập tắt.
  await b.getByRole('button', { name: 'Nhập', exact: true }).click();
  dialog = b.getByRole('dialog', { name: 'Nhập Template' });
  await dialog.getByLabel(ZIP).setInputFiles(template.path);
  await expect(dialog.getByText('Không đổi', { exact: true })).toBeVisible();
  await expect(dialog.getByRole('button', { name: /^Nhập thành v/ })).toBeDisabled();
  await dialog.getByRole('button', { name: 'Hủy' }).click();

  // Kỹ năng chuẩn Agent Skills (một SKILL.md) vào Template vừa nhập: mới, nhập xong editor mở kỹ năng đó.
  const skillMd = join(workDir, 'SKILL.md');
  await writeFile(skillMd, STANDARD_SKILL, 'utf-8');
  await (await openNavGroups(b)).getByRole('button', { name: '+ Nhập kỹ năng' }).click();
  dialog = b.getByRole('dialog', { name: 'Nhập kỹ năng' });
  await dialog.getByLabel(SKILL_FILE).setInputFiles(skillMd);
  await expect(dialog.getByText('report-writer').first()).toBeVisible();
  await dialog.getByRole('button', { name: 'Nhập 1 kỹ năng' }).click();
  await expect(b.getByText(/Đã nhập report-writer/)).toBeVisible();

  // Kỹ năng của org-sample cần tool `metrics_query` mà Template đang chạy của org-sample-b không có: báo lỗi, không nhập.
  await b.getByRole('button', { name: 'Chọn Template để sửa' }).click();
  await b.getByRole('option', { name: /bàn dịch vụ/i }).click();
  await expect(b.getByText('Org đang dùng').first()).toBeVisible();
  await (await openNavGroups(b)).getByRole('button', { name: '+ Nhập kỹ năng' }).click();
  dialog = b.getByRole('dialog', { name: 'Nhập kỹ năng' });
  await dialog.getByLabel(SKILL_FILE).setInputFiles(skill.path);
  await expect(dialog.getByText('Có lỗi', { exact: true })).toBeVisible();
  await expect(dialog.getByText(/metrics_query/).first()).toBeVisible();
  await dialog.getByRole('button', { name: 'Hủy' }).click();

  // org-sample mở một space rồi xuất kèm người.
  await a.goto('/admin');
  await a.getByRole('tab', { name: 'Spaces' }).click();
  await a.getByRole('button', { name: 'Mở space', exact: true }).click();
  let form = a.getByRole('dialog', { name: 'Mở space mới' });
  await form.getByLabel('Tên space').fill('Lớp xuất E2E');
  const person = form.getByRole('listitem').first().getByRole('checkbox');
  const personName = (await form.getByRole('listitem').first().locator('label span').textContent())?.trim() ?? '';
  await person.check();
  await form.getByRole('button', { name: 'Mở space', exact: true }).click();
  await expect(a.getByText(/Đã mở Lớp xuất E2E/)).toBeVisible({ timeout: 30_000 });
  await a.getByRole('row', { name: /Lớp xuất E2E/ }).getByRole('button', { name: 'Xuất', exact: true }).click();
  const exportDialog = a.getByRole('dialog', { name: /Xuất space Lớp xuất E2E/ });
  await exportDialog.getByRole('checkbox', { name: /Kèm người/ }).check();
  const space = await download(a, exportDialog.getByRole('button', { name: 'Tải gói' }));
  expect(space.name).toMatch(/\.zip$/);

  // Nhập lại vào chính org-sample: Template trong gói là Template org đang chạy nên không ghi đè; nhập thành bản sao
  // với id mới, rồi form mở space hiện sẵn tên và người từ gói.
  await a.getByRole('button', { name: 'Nhập space' }).click();
  dialog = a.getByRole('dialog', { name: 'Nhập space' });
  await dialog.getByLabel(ZIP).setInputFiles(space.path);
  await expect(dialog.getByText('Tên: Lớp xuất E2E')).toBeVisible();
  await expect(dialog.getByText('Tổ chức đang dùng', { exact: true })).toBeVisible();
  await dialog.getByLabel('Id Template mới').fill('sample-lop-e2e');
  await dialog.getByRole('button', { name: 'Kiểm tra lại' }).click();
  await expect(dialog.getByText('Template mới', { exact: true })).toBeVisible();
  await dialog.getByRole('button', { name: 'Nhập thành v1' }).click();
  form = a.getByRole('dialog', { name: 'Mở space mới' });
  await expect(form.getByLabel('Tên space')).toHaveValue('Lớp xuất E2E');
  await expect(form.getByRole('listitem').filter({ hasText: personName }).getByRole('checkbox')).toBeChecked();
  await form.getByRole('button', { name: 'Mở space', exact: true }).click();
  await expect(a.getByRole('row', { name: /Lớp xuất E2E/ })).toHaveCount(2, { timeout: 30_000 });
});
