import { expect, test, type Page } from '@playwright/test';
import { signIn } from './support/ux';
import { apiAs } from './support/workspace';

/**
 * Spec 049 (CV-7): gõ khi agent đang chạy = chỉnh hướng. Enter gửi chữ làm chỉ dẫn cho agent đang làm (agent đọc ở bước
 * kế tiếp, không ngắt bước đang chạy); Alt+Enter xếp thành việc mới. Chỉ dẫn tới lúc agent đang viết câu trả lời cuối
 * thành việc kế tiếp, không bị bỏ. Model scripted: `tests/e2e/model-scripts/redirect.json` (lượt chậm nhờ
 * `stream_delay_ms`; câu trả lời cho biết run có thấy chỉ dẫn trong history không).
 */
const USER = 'user-sample-manager';
const AGENT = 'Điều phối rà soát kho';
const REDIRECTING = new RegExp(`^Chỉnh hướng ${AGENT} đang làm`);

async function newConversation(page: Page) {
  await page.getByRole('region', { name: 'Agent & cuộc trò chuyện' })
    .getByRole('button', { name: /^Điều phối rà soát kho/ }).first().click();
  await page.getByRole('button', { name: 'Cuộc trò chuyện mới' }).first().click();
}

const composer = (page: Page) => page.getByRole('combobox').last();
const answer = (page: Page, text: string) =>
  page.getByRole('article', { name: /^Tin nhắn từ / }).filter({ hasText: text });

test('gõ khi agent đang chạy: Enter là chỉ dẫn agent đọc ở bước kế tiếp, Alt+Enter xếp việc mới', {
  tag: ['@goal:H2', '@ns:CV-7'],
}, async ({ page }, testInfo) => {
  await signIn(page, USER);
  await newConversation(page);
  await composer(page).fill('Phân tích đơn xuất trễ kho-a (REDIRECT-E2E).');
  await composer(page).press('Enter');

  // Việc đang chạy: ô soạn đổi sang chỉnh hướng, nút gửi nói rõ gửi cho ai.
  const input = page.getByRole('combobox', { name: REDIRECTING });
  await expect(input).toBeVisible({ timeout: 15_000 });
  await input.fill('Chỉ xem quy định mới nhất thôi');
  await expect(page.getByRole('button', { name: `Gửi chỉ dẫn cho ${AGENT}` })).toBeEnabled();
  await page.screenshot({ path: testInfo.outputPath('redirect-typing.png') });
  await input.press('Enter');
  await expect(page.getByText(`Điều hướng việc của ${AGENT}`).first()).toBeVisible();
  await expect(page.getByText('Chỉ xem quy định mới nhất thôi').first()).toBeVisible();

  // Alt+Enter: tin mới xếp sau việc đang chạy.
  await input.fill('LATE-FOLLOWUP việc xếp hàng sau');
  await input.press('Alt+Enter');
  await expect(page.getByTestId('queued-notice')).toContainText('Chờ · bắt đầu sau việc hiện tại');
  await page.screenshot({ path: testInfo.outputPath('redirect-sent.png') });

  // Agent đọc chỉ dẫn ở bước kế tiếp (câu trả lời của kịch bản chỉ có khi history có chỉ dẫn), rồi việc xếp hàng chạy.
  await expect(answer(page, 'REDIRECT-E2E: đã làm theo chỉ dẫn mới.')).toBeVisible({ timeout: 60_000 });
  await expect(answer(page, 'Việc tiếp nối LATE-FOLLOWUP')).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole('combobox', { name: REDIRECTING })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('redirect-done.png'), fullPage: true });
});

test('chỉ dẫn tới khi agent đang viết câu trả lời cuối thành việc kế tiếp', {
  tag: ['@goal:H2', '@ns:CV-7'],
}, async ({ page }, testInfo) => {
  await signIn(page, USER);
  await newConversation(page);
  await composer(page).fill('Tổng hợp đơn xuất trễ kho-a (REDIRECT-LATE-E2E).');
  await composer(page).press('Enter');

  // Câu trả lời cuối đang hiện dần: gõ chỉ dẫn lúc này, agent không còn bước nào để đọc nó.
  await expect(page.getByRole('article', { name: /^Câu trả lời đang viết từ / })).toBeVisible({ timeout: 30_000 });
  const input = page.getByRole('combobox', { name: REDIRECTING });
  await input.fill('LATE-FOLLOWUP thêm dòng tóm tắt kho-b');
  await input.press('Enter');

  await expect(answer(page, 'REDIRECT-LATE-E2E xong')).toBeVisible({ timeout: 60_000 });
  await expect(answer(page, 'Việc tiếp nối LATE-FOLLOWUP: đã thêm dòng tóm tắt kho-b.')).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText(`Gửi khi ${AGENT} đã trả lời xong · thành việc #2`)).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('redirect-late.png'), fullPage: true });

  // Hai việc đã xong; việc thứ hai mở bằng chính tin chỉ dẫn.
  const conversationId = new URL(page.url()).pathname.split('/').pop()!;
  const api = await apiAs(USER);
  const requests = (await (await api.get(`conversations/${conversationId}/requests`)).json()).items as
    { status: string; task_number: number | null }[];
  expect(requests.map((item) => item.status)).toEqual(['finished', 'finished']);
});
