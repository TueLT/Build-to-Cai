import { expect, test, type APIRequestContext, type Page } from '@playwright/test';
import { signIn } from './support/ux';
import { apiAs } from './support/workspace';

/**
 * Spec 166 (AC-1): màn Hoạt động — việc của chính người dùng theo ba phần (Đang làm, Đã lên lịch, Đã xong); Dừng một việc
 * đang chờ, Tạm dừng lịch, Mở hội thoại, lọc một agent, và cùng nội dung ở tab Hoạt động của hồ sơ agent.
 * Model scripted: `tests/e2e/model-scripts/activity.json`.
 */
const USER = 'user-sample-manager';
const AGENT_ID = 'sample-orchestrator';
const AGENT = 'Điều phối rà soát kho';
const SHOTS = 'test-results/activity';

type Item = { request_id: string; conversation_id: string; state: string };

async function send(api: APIRequestContext, text: string): Promise<string> {
  const created = await api.post('conversations', {
    headers: { 'Idempotency-Key': crypto.randomUUID() }, data: { target_agent_id: AGENT_ID } });
  expect(created.status(), await created.text()).toBe(201);
  const conversationId = (await created.json()).conversation_id as string;
  const posted = await api.post(`conversations/${conversationId}/messages`, {
    headers: { 'Idempotency-Key': crypto.randomUUID() }, data: { target_agent_id: AGENT_ID, text } });
  expect(posted.status(), await posted.text()).toBe(202);
  return conversationId;
}

/** Trạng thái việc của một hội thoại trên `GET /activity` (đang làm trước, rồi đã xong). */
async function stateOf(api: APIRequestContext, conversationId: string): Promise<string | null> {
  const view = await (await api.get('activity')).json();
  const item = [...view.in_progress, ...view.completed].find((entry: Item) => entry.conversation_id === conversationId);
  return item?.state ?? null;
}

const panelRows = (page: Page, text: string) => page.getByTestId('activity-panel').getByTestId('activity-item').filter({ hasText: text });

test('màn Hoạt động: việc chờ bạn, lịch đang bật, việc đã xong; dừng việc, tạm dừng lịch, mở hội thoại, lọc agent', {
  tag: ['@goal:H2', '@ns:AC-1'],
}, async ({ page }) => {
  test.setTimeout(150_000);
  const stamp = Date.now();
  const api = await apiAs(USER);
  let routineId: string | null = null;
  try {
    // Việc xong trước (mỗi người một lượt chạy cùng lúc ở E2E), rồi việc dừng lại hỏi người dùng.
    const doneId = await send(api, `ACTIVITY-E2E-DONE ${stamp}: tóm tắt đơn xuất trễ kho-a`);
    await expect.poll(() => stateOf(api, doneId), { timeout: 60_000 }).toBe('finished');
    const waitingId = await send(api, `ACTIVITY-E2E-WAIT ${stamp}: kiểm tồn kho trước khi giao`);
    await expect.poll(() => stateOf(api, waitingId), { timeout: 60_000 }).toBe('waiting_you');
    const routine = await api.post('routines', {
      headers: { 'Idempotency-Key': crypto.randomUUID() },
      data: { agent_id: AGENT_ID, task_content: `ACTIVITY-E2E-ROUTINE ${stamp}: báo cáo tồn kho sáng`, schedule: '08:00',
        timezone: 'Asia/Ho_Chi_Minh', enabled: true },
    });
    expect(routine.status(), await routine.text()).toBe(201);
    routineId = (await routine.json()).routine_id;

    await signIn(page, USER);
    await page.getByRole('button', { name: 'Hoạt động', exact: true }).click();
    await expect(page).toHaveURL(/\/activity$/);
    await expect(page.getByRole('heading', { name: 'Hoạt động', level: 1 })).toBeVisible();

    const waiting = panelRows(page, `ACTIVITY-E2E-WAIT ${stamp}`);
    const done = panelRows(page, `ACTIVITY-E2E-DONE ${stamp}`);
    const scheduled = page.getByTestId('activity-scheduled').filter({ hasText: `ACTIVITY-E2E-ROUTINE ${stamp}` });
    await expect(waiting.getByText('Chờ bạn', { exact: true })).toBeVisible();
    await expect(waiting).toContainText('việc #1');
    await expect(done.getByText('Xong', { exact: true })).toBeVisible();
    await expect(scheduled).toContainText('Lần chạy tới:');
    await page.screenshot({ path: `${SHOTS}/desktop-activity.png`, fullPage: true });

    // Dừng hỏi lại trước; việc đang chờ chuyển sang Đã xong với Đã hủy.
    await waiting.getByRole('button', { name: /^Dừng/ }).click();
    await expect(page.getByText(`Dừng việc này của ${AGENT}? Phần đã làm vẫn ở hội thoại.`)).toBeVisible();
    await page.getByRole('button', { name: 'Dừng việc', exact: true }).click();
    await expect(page.getByText('Đã dừng việc.')).toBeVisible();
    await expect(waiting.getByText('Đã hủy', { exact: true })).toBeVisible();
    expect(await stateOf(api, waitingId)).toBe('cancelled');

    // Tạm dừng lịch là nút riêng: lịch rời Đã lên lịch, routine vẫn còn (tắt).
    await scheduled.getByRole('button', { name: /^Tạm dừng lịch/ }).click();
    await expect(page.getByText(/Đã tạm dừng lịch/)).toBeVisible();
    await expect(scheduled).toHaveCount(0);
    expect((await (await api.get(`routines/${routineId}`)).json()).enabled).toBe(false);

    // Lọc một agent: URL giữ lựa chọn; agent khác không có việc này.
    await page.getByRole('button', { name: 'Agent: Mọi agent' }).click();
    await page.locator('[role="option"][data-value="stock-analyst"]').click();
    await expect(page).toHaveURL(/\/activity\?agent=stock-analyst$/);
    await expect(done).toHaveCount(0);
    await page.goto(`/activity?agent=${AGENT_ID}`);
    await expect(done.getByText('Xong', { exact: true })).toBeVisible();

    // Mở đi tới hội thoại của việc.
    await done.getByRole('button', { name: /^Mở hội thoại/ }).click();
    await expect(page).toHaveURL(new RegExp(`/conversations/${doneId}`));
    await expect(page.getByText('ACTIVITY-E2E-DONE: 3 đơn xuất trễ ở kho-a').first()).toBeVisible();

    // Tab Hoạt động của hồ sơ agent: cùng danh sách, chỉ của agent này; việc được giao ở dưới.
    await page.getByRole('button', { name: `Xem hồ sơ ${AGENT}` }).first().click();
    await page.getByRole('tab', { name: 'Hoạt động' }).click();
    await expect(done.getByText('Xong', { exact: true })).toBeVisible();
    await expect(page.getByRole('heading', { name: /Việc được giao/ })).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/desktop-agent-tab.png` });

    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/activity');
    await expect(done.getByText('Xong', { exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: `${SHOTS}/phone-activity.png`, fullPage: true });
  } finally {
    // Không để lịch của test chạy trong org dùng chung.
    if (routineId) {
      const current = await (await api.get(`routines/${routineId}`)).json();
      if (current.enabled) await api.patch(`routines/${routineId}`, {
        data: { expected_version: current.version, enabled: false }, headers: { 'Idempotency-Key': crypto.randomUUID() } });
    }
    await api.dispose();
  }
});
