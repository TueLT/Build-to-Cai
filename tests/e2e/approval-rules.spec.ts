import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import {
  apiAs, approveFromConversation, loginAs, openNotifications, startConversation, switchPersona,
} from './support/workspace';

/**
 * Spec 167 (north-star AV-2, AV-3, AP-6, AD-6, CV-10), luồng `_sample` của `chat-approval-task.spec.ts`:
 * requester sửa tiêu đề bản nháp rồi duyệt kèm "Luôn cho phép việc này" → người nhận nhận đúng bản đã sửa; lần sau cùng agent
 * đề xuất cùng hành động thì bộ duyệt tự duyệt theo quy tắc (bộ duyệt giả `CAI_SCRIPTED_APPROVAL_REVIEWER=rules`, không
 * gọi model); Cài đặt › Chế độ duyệt hiện và xóa quy tắc. Người quản trị thấy phần của tổ chức.
 * Model scripted: tests/e2e/model-scripts/sample.json.
 */
const MANAGER = 'user-sample-manager';
const ASK = 'Phân tích đơn xuất trễ ở kho-a tuần này.';
const EDITED = 'Rà soát đơn xuất trễ kho-a (E2E, đã sửa)';

/** `scope`: chỉ quét vùng này (thẻ duyệt); không truyền thì cả trang. */
async function expectNoAxeViolations(page: Page, scope?: string) {
  const builder = new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']);
  const scan = await (scope ? builder.include(scope) : builder).analyze();
  expect(scan.violations.map((violation) => `${violation.id}: ${violation.nodes.map((node) => node.target.join(" ")).join(", ")}`)).toEqual([]);
}

/** Trang cài đặt cuộn trong khung riêng: tăng chiều cao viewport để ảnh có cả phần dưới, rồi trả lại. */
async function tallScreenshot(page: Page, path: string) {
  const size = page.viewportSize()!;
  await page.setViewportSize({ width: size.width, height: 2000 });
  await page.screenshot({ path });
  await page.setViewportSize(size);
}

/** Quy tắc dùng chung người mẫu với các spec khác: xóa sạch trước và sau để không spec nào bị tự duyệt ngoài ý muốn. */
async function clearRules(): Promise<void> {
  const api = await apiAs(MANAGER);
  const view = await (await api.get('approval-rules')).json();
  for (const rule of view.rules) {
    const removed = await api.delete(`approval-rules/${rule.rule_id}`, {
      headers: { 'Idempotency-Key': `e2e-rule-${rule.rule_id}-${Date.now()}` } });
    expect(removed.ok()).toBe(true);
  }
  await api.dispose();
}

test.beforeEach(clearRules);
test.afterEach(clearRules);

test('sửa bản nháp, luôn cho phép, lần sau tự duyệt theo quy tắc', {
  tag: ['@goal:H2', '@ns:AV-2', '@ns:AV-3', '@ns:AP-6', '@ns:CV-10'],
}, async ({ page }, testInfo) => {
  testInfo.setTimeout(240_000);
  await loginAs(page, MANAGER);
  await startConversation(page, ASK, 'sample-orchestrator');
  const dialog = await approveFromConversation(page);

  // CV-10: sửa tiêu đề trước khi duyệt.
  await dialog.getByRole('button', { name: 'Sửa bản nháp' }).click();
  const editor = dialog.getByRole('region', { name: 'Sửa trước khi duyệt' });
  await editor.getByLabel('Tiêu đề').fill(EDITED);
  await expect(editor.getByRole('status')).toHaveText('Bạn sẽ duyệt bản đã sửa.');

  // AV-2: "Luôn cho phép việc này" khi chọn Duyệt; câu mặc định sửa được.
  await dialog.getByRole('radio', { name: /^Duyệt/ }).check();
  await dialog.getByRole('checkbox', { name: 'Luôn cho phép việc này' }).check();
  await expect(dialog.getByLabel('Câu quy tắc')).toHaveValue(/^Cho phép Điều phối rà soát kho: /);
  await expectNoAxeViolations(page, '[role="dialog"]');
  await dialog.getByLabel('Câu quy tắc').scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('approval-edit-always-allow.png'), fullPage: true });
  await dialog.getByRole('button', { name: 'Duyệt và cho chạy' }).click();
  await expect(dialog.getByText('Đã chuyển việc', { exact: true })).toBeVisible();
  await dialog.getByRole('button', { name: 'Đóng' }).first().click();

  // Người nhận nhận đúng bản đã sửa.
  await switchPersona(page, 'user-sample-reviewer-1', 'Chuyên viên rà soát 1');
  const notifications = await openNotifications(page);
  await expect(notifications.getByRole('button', { name: new RegExp(`^Được giao việc: ${EDITED.replace(/[()]/g, '\\$&')}`) }))
    .toBeVisible();
  await page.keyboard.press('Escape');

  // Lần sau: cùng agent, cùng hành động → tự duyệt theo quy tắc, không có thẻ chờ duyệt. Câu hỏi có mã RULE-E2E-REPEAT để
  // model scripted đặt tiêu đề khác: việc tự giao không trùng tiêu đề với việc của `chat-approval-task.spec.ts`.
  await switchPersona(page, MANAGER, 'Trưởng vận hành kho');
  await startConversation(page, `${ASK} RULE-E2E-REPEAT`, 'sample-orchestrator');
  const note = page.getByTestId('auto-approval-note');
  await expect(note).toBeVisible({ timeout: 30_000 });
  await note.getByRole('button', { name: 'Xem lý do' }).click();
  await expect(note).toContainText('Theo quy tắc: Cho phép Điều phối rà soát kho');
  await page.screenshot({ path: testInfo.outputPath('auto-approved-by-rule.png'), fullPage: true });

  // AV-3 / AP-6: Cài đặt › Chế độ duyệt hiện quy tắc (phạm vi agent + hành động) và xóa được.
  await page.goto('/settings/approval');
  const rules = page.getByRole('region', { name: 'Quy tắc duyệt' });
  await expect(rules).toContainText('Áp cho: Điều phối rà soát kho · assign_task');
  await expectNoAxeViolations(page);
  await tallScreenshot(page, testInfo.outputPath('settings-approval-rules.png'));
  await rules.getByRole('button', { name: /^Xóa quy tắc: Cho phép Điều phối rà soát kho/ }).click();
  await expect(rules).toContainText('Bạn chưa có quy tắc nào.');

  // Thêm quy tắc Hỏi trước bằng lời.
  const form = rules.getByRole('form', { name: 'Thêm quy tắc của bạn' });
  await form.getByLabel('Câu quy tắc').fill('Hỏi tôi trước khi giao việc cho người ngoài phòng');
  await form.getByRole('button', { name: 'Thêm quy tắc' }).click();
  await expect(rules.getByRole('listitem').filter({ hasText: 'Hỏi tôi trước khi giao việc cho người ngoài phòng' }))
    .toContainText('Hỏi trước');
});

test('người quản trị thấy quy tắc của tổ chức và công tắc thành viên', { tag: ['@goal:H2', '@ns:AD-6'] }, async ({ page }, testInfo) => {
  await loginAs(page, 'user-sample-admin');
  await page.goto('/settings/approval');
  const org = page.getByRole('region', { name: 'Quy tắc của tổ chức' });
  const toggle = org.getByRole('switch', { name: 'Thành viên được thêm quy tắc Tự cho phép' });
  await expect(toggle).toHaveAttribute('aria-checked', 'true');
  await expectNoAxeViolations(page);
  await tallScreenshot(page, testInfo.outputPath('settings-approval-org.png'));
});
