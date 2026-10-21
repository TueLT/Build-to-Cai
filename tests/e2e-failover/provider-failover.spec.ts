import { expect, test, type Page } from '@playwright/test';

/**
 * Spec 120 §6–§7 (C2): provider chính (OpenAI giả) từ chối khóa nên lượt của agent chuyển sang model dự phòng (Claude giả,
 * tools/e2e/fake_providers.py) và người dùng vẫn nhận câu trả lời. Mạch của khóa hỏng mở nên tin nhắn sau đi thẳng sang
 * Claude, không gọi lại OpenAI.
 */
const PROVIDERS = `http://127.0.0.1:${process.env.CAI_E2E_PROVIDER_PORT ?? '8767'}`;

type Seen = { path: string; model: string | null }[];

async function send(page: Page, text: string) {
  const box = page.getByRole('combobox', { name: /^Nhập yêu cầu/ }).or(page.getByRole('textbox', { name: /^Nhập tin nhắn/ }));
  await box.first().fill(text);
  await box.first().press('Enter');
}

function answer(page: Page, marker: string) {
  return page.getByRole('article', { name: 'Tin nhắn từ Điều phối rà soát kho' })
    .filter({ hasText: `Claude dự phòng đã trả lời yêu cầu ${marker}.` });
}

test('OpenAI hỏng khóa: hội thoại vẫn được trả lời bằng Claude dự phòng', { tag: ['@goal:C2', '@ns:MD-1'] },
  async ({ page, request }) => {
    await request.delete(`${PROVIDERS}/__requests`);
    await page.goto('/');
    await page.getByRole('button', { name: 'Chọn người dùng mẫu' }).click();
    await page.locator('[role="option"][data-value="user-sample-manager"]').click();
    await page.getByRole('button', { name: 'Vào bằng người mẫu' }).click();
    await expect(page).toHaveURL(/\/workspace$/);

    const agents = page.getByRole('region', { name: 'Agent & cuộc trò chuyện' });
    await agents.getByRole('button', { name: /^Điều phối rà soát kho/ }).first().click();
    await agents.getByRole('button', { name: 'Cuộc trò chuyện mới' }).first().click();
    await send(page, 'Tóm tắt đơn xuất trễ kho-a (FAILOVER-E2E-1001)');
    await expect(page).toHaveURL(/\/conversations\/(?!new)[^/]+$/);
    await expect(answer(page, 'FAILOVER-E2E-1001')).toBeVisible({ timeout: 60_000 });
    await page.screenshot({ path: 'test-results/failover-1-answer.png', fullPage: true });

    const first: Seen = await (await request.get(`${PROVIDERS}/__requests`)).json();
    const openai = first.filter((item) => item.path === '/v1/responses');
    // Khóa không dùng được: chuyển ngay, không thử lại (Spec 051 chỉ thử lại lỗi tạm thời).
    expect(openai.map((item) => item.model)).toEqual(['gpt-5.6-luna']);
    expect(first.filter((item) => item.path === '/v1/messages').map((item) => item.model)).toEqual(['claude-sonnet-5-5']);

    await send(page, 'Thêm một câu nữa (FAILOVER-E2E-1002)');
    await expect(answer(page, 'FAILOVER-E2E-1002')).toBeVisible({ timeout: 60_000 });
    await page.screenshot({ path: 'test-results/failover-2-follow-up.png', fullPage: true });
    const second: Seen = await (await request.get(`${PROVIDERS}/__requests`)).json();
    expect(second.filter((item) => item.path === '/v1/responses')).toHaveLength(openai.length);
    expect(second.filter((item) => item.path === '/v1/messages')).toHaveLength(2);
  });
