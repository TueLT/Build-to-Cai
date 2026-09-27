import { expect, test } from '@playwright/test';
import { apiAs, composer, loginAs } from './support/workspace';

/**
 * Spec 014 (`_sample`): ops-manager tạo agent từ màn Tác tử → chat với agent mới → tắt agent → request mới
 * bị từ chối `agent_disabled`. Model scripted: tests/e2e/model-scripts/agent-lifecycle.json.
 */
const AGENT = 'e2e-tro-ly-kho';
const NAME = 'Trợ lý kho E2E';

test('tạo agent → chat → tắt → chat bị từ chối', async ({ page }) => {
  await loginAs(page, 'user-sample-manager');
  await page.getByRole('button', { name: 'Tác tử', exact: true }).click();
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

  // Role của người tạo chat được với agent mới.
  const editor = page.getByRole('form', { name: 'Sửa cấu hình agent' });
  await expect(editor.getByRole('heading', { name: NAME })).toBeVisible();
  await editor.getByRole('button', { name: 'Mở chat thử' }).click();
  await expect(page).toHaveURL(/\/conversations\/(?!new)[^/]+$/);
  await composer(page).fill('Chào trợ lý kho');
  await composer(page).press('Enter');
  await expect(page.getByRole('article', { name: `Tin nhắn từ ${NAME}` }))
    .toContainText('Trợ lý kho E2E đã nhận yêu cầu');

  // Tắt agent: màn Tác tử hiện trạng thái, không mở chat được; API từ chối request mới.
  await page.getByRole('button', { name: 'Tác tử', exact: true }).click();
  await page.getByRole('navigation', { name: 'Agent', exact: true }).getByRole('button', { name: new RegExp(NAME) }).click();
  await expect(editor.getByRole('heading', { name: NAME })).toBeVisible();
  await editor.getByRole('button', { name: 'Tắt agent' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Đã tắt agent' })).toBeVisible();
  await expect(editor.getByText(/Agent đang tắt/)).toBeVisible();
  await expect(editor.getByRole('button', { name: 'Mở chat thử' })).toBeDisabled();

  const api = await apiAs('user-sample-manager');
  const refused = await api.post('conversations', {
    headers: { 'Idempotency-Key': `e2e-disabled-${Date.now()}` }, data: { target_agent_id: AGENT },
  });
  expect(refused.status()).toBe(409);
  expect((await refused.json()).code).toBe('agent_disabled');
  await api.dispose();
});
