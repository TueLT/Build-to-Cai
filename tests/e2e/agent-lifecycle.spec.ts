import { expect, test } from '@playwright/test';
import { apiAs, composer, loginAs, openAgentConfig, switchPersona } from './support/workspace';

/**
 * Spec 014 (`_sample`): ops-manager tạo agent từ trang Thành viên → chat với agent mới → org-admin tắt agent (tắt/bật cần
 * `agent.configure`, người giám sát không tự có) → request mới bị từ chối `agent_disabled`. Model scripted:
 * tests/e2e/model-scripts/agent-lifecycle.json.
 */
const AGENT = 'e2e-tro-ly-kho';
const NAME = 'Trợ lý kho E2E';

test('tạo agent → chat → tắt → chat bị từ chối', async ({ page }) => {
  await loginAs(page, 'user-sample-manager');
  await page.getByRole('button', { name: 'Thành viên', exact: true }).click();
  await page.getByRole('button', { name: 'Tạo agent', exact: true }).click();

  const form = page.getByRole('form', { name: 'Tạo agent mới' });
  // Chỉ lựa chọn người tạo được gắn: role giám sát là role của chính họ.
  await expect(form.getByRole('button', { name: 'Role giám sát' })).toContainText('ops-manager');
  await form.getByLabel(/ID agent/).fill(AGENT);
  await form.getByLabel('Tên agent').fill(NAME);
  await form.getByLabel('Chuyên môn').fill('Tra cứu kho (E2E)');
  await form.getByLabel('Instructions').fill('Trả lời ngắn gọn; dữ liệu tổng hợp.');
  await form.getByRole('button', { name: 'Tạo agent', exact: true }).click();
  await expect(page.getByRole('status').filter({ hasText: `Đã tạo agent ${AGENT}` })).toBeVisible();

  // Tạo xong mở hồ sơ agent mới ở tab Cấu hình; role của người tạo chat được với agent mới.
  const profile = page.getByRole('article', { name: NAME });
  await expect(profile.getByRole('tab', { name: 'Cấu hình', exact: true })).toHaveAttribute('aria-selected', 'true');
  await profile.getByRole('button', { name: 'Nhắn agent' }).click();
  await expect(page).toHaveURL(/\/conversations\/(?!new)[^/]+$/);
  await composer(page).fill('Chào trợ lý kho');
  await composer(page).press('Enter');
  await expect(page.getByRole('article', { name: `Tin nhắn từ ${NAME}` }))
    .toContainText('Trợ lý kho E2E đã nhận yêu cầu');

  // Tắt agent (org-admin): tab Cấu hình hiện trạng thái, danh bạ có badge "Đã tắt"; API từ chối request mới.
  await switchPersona(page, 'user-sample-admin', 'Quản trị org mẫu');
  const editor = await openAgentConfig(page, NAME);
  await editor.getByRole('button', { name: 'Tắt agent' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Đã tắt agent' })).toBeVisible();
  await expect(editor.getByText(/Agent đang tắt/)).toBeVisible();
  await expect(page.getByRole('complementary', { name: 'Danh bạ' }).getByRole('button', { name: new RegExp(`^${NAME}`) }))
    .toContainText('Đã tắt');

  const api = await apiAs('user-sample-manager');
  const refused = await api.post('conversations', {
    headers: { 'Idempotency-Key': `e2e-disabled-${Date.now()}` }, data: { target_agent_id: AGENT },
  });
  expect(refused.status()).toBe(409);
  expect((await refused.json()).code).toBe('agent_disabled');
  await api.dispose();
});
