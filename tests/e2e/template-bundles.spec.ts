import { mkdtemp, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { Browser, Locator, Page } from '@playwright/test';
import { applyLanguage, expect, t, tKey, tPattern, test } from './support/journey';
import { loginAs } from './support/workspace';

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

/** Trang riêng (context riêng) ở ngôn ngữ của project, đăng nhập bằng người mẫu. */
async function openAs(browser: Browser, principalId: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await applyLanguage(page);
  await loginAs(page, principalId);
  return page;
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
  const nav = page.getByRole('navigation', { name: t('Các mục cấu hình') });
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
  const a = await openAs(browser, ADMIN_A);
  await a.goto('/template');
  const template = await download(a, a.getByRole('button', { name: t('Xuất'), exact: true }));
  expect(template.name).toMatch(/^_sample-v\d+\.zip$/);
  await expect(a.getByText(t('Đã tải {{file}}.', { file: template.name }))).toBeVisible();

  const navA = await openNavGroups(a);
  await navA.getByRole('button', { name: /Rà soát tồn kho/ }).first().click();
  const skill = await download(a, a.getByRole('button', { name: t('Xuất kỹ năng') }));
  expect(skill.name).toBe('stock-review.zip');

  // org-sample-b nhập Template: Template mới v1, picker chuyển sang Template vừa nhập (org không chạy nó).
  const b = await openAs(browser, ADMIN_B);
  await b.goto('/template');
  await b.getByRole('button', { name: t('Nhập'), exact: true }).click();
  let dialog = b.getByRole('dialog', { name: t('Nhập Template') });
  await dialog.getByLabel(t(ZIP)).setInputFiles(template.path);
  await expect(dialog.getByText(t('Template mới'), { exact: true })).toBeVisible();
  await dialog.getByRole('button', { name: t('Nhập thành v{{version}}', { version: 1 }) }).click();
  await expect(b.getByText(tPattern('Đã nhập Template {{name}} v{{version}}.', { version: 1 }))).toBeVisible();
  await expect(b.getByText(t('Org không dùng Template này; nó dùng để mở space. Lưu tạo version định nghĩa mới, space đang dùng chỉ đổi khi bạn nâng version ở tab Spaces.')).first()).toBeVisible();

  // Nhập lại đúng gói đó: không có gì thay đổi, nút nhập tắt.
  await b.getByRole('button', { name: t('Nhập'), exact: true }).click();
  dialog = b.getByRole('dialog', { name: t('Nhập Template') });
  await dialog.getByLabel(t(ZIP)).setInputFiles(template.path);
  await expect(dialog.getByText(t('Không đổi'), { exact: true })).toBeVisible();
  await expect(dialog.getByRole('button', { name: tPattern('Nhập thành v{{version}}', {}, { start: true }) })).toBeDisabled();
  await dialog.getByRole('button', { name: t('Hủy') }).click();

  // Kỹ năng chuẩn Agent Skills (một SKILL.md) vào Template vừa nhập: mới, nhập xong editor mở kỹ năng đó.
  const skillMd = join(workDir, 'SKILL.md');
  await writeFile(skillMd, STANDARD_SKILL, 'utf-8');
  await (await openNavGroups(b)).getByRole('button', { name: `+ ${t('Nhập kỹ năng')}` }).click();
  dialog = b.getByRole('dialog', { name: t('Nhập kỹ năng') });
  await dialog.getByLabel(t(SKILL_FILE)).setInputFiles(skillMd);
  await expect(dialog.getByText('report-writer').first()).toBeVisible();
  await dialog.getByRole('button', { name: t('Nhập {{count}} kỹ năng', { count: 1 }) }).click();
  await expect(b.getByText(tPattern('Đã nhập {{skills}} (v{{version}}).', { skills: 'report-writer' }))).toBeVisible();

  // Kỹ năng của org-sample cần tool `metrics_query` mà Template đang chạy của org-sample-b không có: báo lỗi, không nhập.
  await b.getByRole('button', { name: t('Chọn Template để sửa') }).click();
  await b.getByRole('option', { name: /bàn dịch vụ/i }).click();
  await expect(b.getByText(t('Org đang dùng')).first()).toBeVisible();
  await (await openNavGroups(b)).getByRole('button', { name: `+ ${t('Nhập kỹ năng')}` }).click();
  dialog = b.getByRole('dialog', { name: t('Nhập kỹ năng') });
  await dialog.getByLabel(t(SKILL_FILE)).setInputFiles(skill.path);
  await expect(dialog.getByText(t('Có lỗi'), { exact: true })).toBeVisible();
  await expect(dialog.getByText(/metrics_query/).first()).toBeVisible();
  await dialog.getByRole('button', { name: t('Hủy') }).click();

  // org-sample mở một space rồi xuất kèm người.
  await a.goto('/admin');
  await a.getByRole('tab', { name: t('Spaces') }).click();
  await a.getByRole('button', { name: tKey('admin.spaces.open'), exact: true }).click();
  let form = a.getByRole('dialog', { name: t('Mở space mới') });
  await form.getByLabel(t('Tên space')).fill('Lớp xuất E2E');
  const person = form.getByRole('listitem').first().getByRole('checkbox');
  const personName = (await form.getByRole('listitem').first().locator('label span').textContent())?.trim() ?? '';
  await person.check();
  await form.getByRole('button', { name: tKey('admin.spaces.submitOpen'), exact: true }).click();
  // Báo thêm số agent tắt khi người được chọn không giữ role giám sát agent nào.
  const opened = { name: 'Lớp xuất E2E' };
  await expect(a.getByText(tPattern('Đã mở {{name}}.', opened))
    .or(a.getByText(tPattern('Đã mở {{name}}; {{count}} agent tắt vì không ai giữ role giám sát.', opened))))
    .toBeVisible({ timeout: 30_000 });
  await a.getByRole('row', { name: /Lớp xuất E2E/ }).getByRole('button', { name: t('Xuất'), exact: true }).click();
  const exportDialog = a.getByRole('dialog', { name: t('Xuất space {{name}}', { name: 'Lớp xuất E2E' }) });
  await exportDialog.getByRole('checkbox', { name: t('Kèm người (id, tên, vai trò; không có email)') }).check();
  const space = await download(a, exportDialog.getByRole('button', { name: t('Tải gói') }));
  expect(space.name).toMatch(/\.zip$/);

  // Nhập lại vào chính org-sample: Template trong gói là Template org đang chạy nên không ghi đè; nhập thành bản sao
  // với id mới, rồi form mở space hiện sẵn tên và người từ gói.
  await a.getByRole('button', { name: t('Nhập space') }).click();
  dialog = a.getByRole('dialog', { name: t('Nhập space') });
  await dialog.getByLabel(t(ZIP)).setInputFiles(space.path);
  await expect(dialog.getByText(t('Tên: {{name}}', { name: 'Lớp xuất E2E' }))).toBeVisible();
  const copyId = dialog.getByLabel(t('Id Template mới'));
  const chooseCopy = dialog.getByRole('button', { name: t('Nhập thành bản sao') });
  // Nếu org đang chạy Template trong gói thì backend bắt buộc bản sao và hiện ô id ngay.
  // Nếu org chỉ đã có cùng nội dung thì admin phải chọn nhập thành bản sao trước.
  if (!(await copyId.isVisible())) await chooseCopy.click();
  await expect(copyId).toBeVisible();
  await copyId.fill('sample-lop-e2e');
  await dialog.getByRole('button', { name: t('Kiểm tra lại') }).click();
  await expect(dialog.getByText(t('Template mới'), { exact: true })).toBeVisible();
  await dialog.getByRole('button', { name: t('Nhập thành v{{version}}', { version: 1 }) }).click();
  form = a.getByRole('dialog', { name: t('Mở space mới') });
  await expect(form.getByLabel(t('Tên space'))).toHaveValue('Lớp xuất E2E');
  await expect(form.getByRole('listitem').filter({ hasText: personName }).getByRole('checkbox')).toBeChecked();
  await form.getByRole('button', { name: tKey('admin.spaces.submitOpen'), exact: true }).click();
  await expect(a.getByRole('row', { name: /Lớp xuất E2E/ })).toHaveCount(2, { timeout: 30_000 });
});
