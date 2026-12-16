import { expect, test, type APIRequestContext } from '@playwright/test';
import { signIn } from './support/ux';

/**
 * Spec 140 §6 (AC-3, AG-4): hội thoại có tin mới của agent chưa xem thì thanh bên đánh dấu (chấm, tên đậm, chữ cho trình
 * đọc màn hình); mở hội thoại thì dấu mất. Ẩn agent khỏi thanh bên rồi hiện lại từ nhóm "Agent đã ẩn".
 */
const API = `http://127.0.0.1:${process.env.CAI_E2E_API_PORT ?? '8000'}/api/v1`;
const MANAGER = 'user-sample-manager';

async function resetHiddenAgents(request: APIRequestContext): Promise<void> {
  const response = await request.put(`${API}/hidden-agents`, { headers: {
    'X-Dev-User': MANAGER, 'Idempotency-Key': crypto.randomUUID(),
  }, data: { agent_ids: [] } });
  expect(response.ok(), await response.text()).toBe(true);
}

test.beforeEach(async ({ request }) => resetHiddenAgents(request));
test.afterEach(async ({ request }) => resetHiddenAgents(request));

async function listed(request: APIRequestContext, conversationId: string) {
  const response = await request.get(`${API}/conversations`, { headers: { 'X-Dev-User': MANAGER } });
  const items = (await response.json()).items as { conversation_id: string; unread: boolean; waiting_reason: string | null }[];
  return items.find((item) => item.conversation_id === conversationId);
}

test('tin mới của agent: dòng hội thoại có chấm chưa đọc, mở ra thì hết @goal:E1 @ns:AC-3', async ({ page, request }) => {
  test.setTimeout(120_000);
  const code = `UN${Date.now().toString(36).toUpperCase()}`;
  const headers = { 'X-Dev-User': MANAGER, 'Idempotency-Key': crypto.randomUUID() };
  const created = await request.post(`${API}/conversations`, { headers, data: { target_agent_id: 'sample-orchestrator' } });
  expect(created.status()).toBe(201);
  const conversationId = (await created.json()).conversation_id as string;
  const sent = await request.post(`${API}/conversations/${conversationId}/messages`, {
    headers: { ...headers, 'Idempotency-Key': crypto.randomUUID() },
    data: { text: `${code} phân tích đơn xuất trễ ở kho-a tuần này`, target_agent_id: 'sample-orchestrator' },
  });
  expect(sent.status()).toBe(202);
  // Agent (model scripted) trả lời khi người dùng chưa mở hội thoại.
  await expect.poll(async () => (await listed(request, conversationId))?.unread, { timeout: 60_000 }).toBe(true);

  await signIn(page, MANAGER);
  await page.goto('/tasks');
  const sidebar = page.locator('aside.sidebar');
  const agent = sidebar.getByRole('button', { name: /^Điều phối rà soát kho\s*,.*có tin chưa đọc/ });
  await expect(agent).toBeVisible();
  if (await agent.getAttribute('aria-expanded') === 'false') await agent.click();
  const row = sidebar.getByRole('button', { name: new RegExp(`^${code}.*có tin chưa đọc`) });
  await expect(row.getByTestId('conversation-unread')).toBeVisible();

  await row.click();
  await expect(page).toHaveURL(new RegExp(`/conversations/${conversationId}$`));
  await expect(sidebar.locator('.conversation.active').getByTestId('conversation-unread')).toHaveCount(0);
  await expect.poll(async () => (await listed(request, conversationId))?.unread).toBe(false);
});

test('ẩn agent khỏi thanh bên rồi hiện lại từ nhóm "Agent đã ẩn" @goal:E1 @ns:AG-4', async ({ page }) => {
  await signIn(page, MANAGER);
  const sidebar = page.locator('aside.sidebar');
  const reader = sidebar.locator('[data-agent-id="policy-reader"]');
  await reader.hover();
  const hidden = page.waitForResponse((response) => response.url().endsWith('/api/v1/hidden-agents')
    && response.request().method() === 'PUT' && response.ok());
  await sidebar.getByRole('button', { name: 'Ẩn Đọc quy định kho khỏi thanh bên' }).click();
  await hidden;
  await expect(reader).toHaveCount(0);
  const group = sidebar.getByRole('button', { name: 'Agent đã ẩn (1)' });
  await group.click();
  const list = sidebar.getByRole('list', { name: 'Agent đã ẩn (1)' });
  await expect(list).toContainText('Đọc quy định kho');

  // Lưu theo tài khoản: tải lại trang vẫn ẩn.
  await page.reload();
  await expect(sidebar.getByRole('button', { name: 'Agent đã ẩn (1)' })).toBeVisible();
  await expect(sidebar.locator('[data-agent-id="policy-reader"]')).toHaveCount(0);
  await sidebar.getByRole('button', { name: 'Agent đã ẩn (1)' }).click();
  const shown = page.waitForResponse((response) => response.url().endsWith('/api/v1/hidden-agents')
    && response.request().method() === 'PUT' && response.ok());
  await sidebar.getByRole('button', { name: 'Hiện lại Đọc quy định kho ở thanh bên' }).click();
  await shown;
  await expect(sidebar.locator('[data-agent-id="policy-reader"]')).toBeVisible();
  await expect(sidebar.getByRole('button', { name: /^Agent đã ẩn/ })).toHaveCount(0);
});
