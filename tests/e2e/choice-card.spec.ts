import { expect, test, type Page } from '@playwright/test';

/**
 * Spec 086: thẻ trắc nghiệm trên câu hỏi của agent (`ask_requester` có `choices`), bấm trên trình duyệt thật và gửi
 * đúng một reply `choice_answers`; run chạy tiếp. Model scripted: tests/e2e/model-scripts/choice-card.json.
 * Ảnh chụp từng bước nằm trong thư mục output của test (test-results/) để soi lỗi giao diện.
 */
const AGENT_MESSAGE = 'Tin nhắn từ Điều phối rà soát kho';

/** Đăng nhập bằng người mẫu và chờ menu tài khoản ở chân sidebar (nút đổi danh tính cũ không còn). */
async function loginAs(page: Page, principalId: string): Promise<void> {
  await page.goto('/');
  await page.getByRole('button', { name: 'Chọn người dùng mẫu' }).click();
  await page.locator(`[role="option"][data-value="${principalId}"]`).click();
  await page.getByRole('button', { name: 'Vào bằng người mẫu' }).click();
  await expect(page.getByRole('button', { name: /^Tài khoản:/ })).toBeVisible();
}

/** Giao việc từ composer ở trang chủ; agent nhận việc mặc định là đỉnh tuyến báo cáo (Điều phối rà soát kho). */
async function assign(page: Page, text: string): Promise<void> {
  await expect(page.getByRole('button', { name: 'Agent nhận việc' })).toContainText('Điều phối rà soát kho');
  await page.getByRole('textbox', { name: 'Nội dung giao việc' }).fill(text);
  await page.getByRole('button', { name: 'Giao việc', exact: true }).click();
  // Giao từ trang chủ thì URL hiện vẫn ở /conversations/new (lỗi có sẵn trên main), nên chờ tin nhắn đã gửi.
  await expect(page.getByRole('log', { name: 'Nội dung cuộc trò chuyện' })).toContainText(text);
}

test('một câu chọn một: bấm phương án là gửi, run chạy tiếp', async ({ page }, testInfo) => {
  await loginAs(page, 'user-sample-manager');
  await assign(page, 'CHOICE-E2E-1 chọn kho để kiểm trước.');

  const card = page.getByRole('group', { name: 'Câu hỏi trắc nghiệm' });
  await expect(card).toContainText('Kiểm kho nào trước?');
  await expect(card.getByTestId('choice-recommended')).toHaveText('Đề xuất');
  await expect(card.getByTestId('choice-counter')).toHaveCount(0);
  await expect(card.getByTestId('choice-other')).toBeVisible();
  // Có thẻ thì không có nút "Trả lời" cũ.
  await expect(page.getByRole('group', { name: 'Trả lời nhanh' })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('1-single-card.png'), fullPage: true });

  const replies = page.waitForRequest((request) => request.method() === 'POST' && /\/runs\/[^/]+\/replies$/.test(request.url()));
  await card.getByRole('button', { name: /Kho B/ }).click();
  const body = (await replies).postDataJSON();
  expect(body).toMatchObject({ choice_answers: [{ question_index: 0, selected: [0] }] });
  expect(body.text).toBeUndefined();

  await expect(page.getByText('Kho: Kho B', { exact: true })).toBeVisible();
  await expect(page.getByRole('article', { name: AGENT_MESSAGE }).filter({ hasText: 'Đã nhận lựa chọn kho (E2E).' }))
    .toBeVisible();
  await expect(card).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('2-single-answered.png'), fullPage: true });
});

test('hai câu, câu sau chọn nhiều kèm "Khác": xem lại rồi gửi một reply', async ({ page }, testInfo) => {
  await loginAs(page, 'user-sample-manager');
  await assign(page, 'CHOICE-E2E-2 gửi thông báo ca.');

  const card = page.getByRole('group', { name: 'Câu hỏi trắc nghiệm' });
  await expect(card.getByTestId('choice-counter')).toHaveText('1/2');
  await expect(card.getByTestId('choice-header')).toHaveText('Đối tượng');
  await page.screenshot({ path: testInfo.outputPath('1-question-1.png'), fullPage: true });

  // Câu chọn một không phải câu cuối: bấm là sang câu kế, chưa gửi gì.
  await card.getByRole('button', { name: /Tài xế/ }).click();
  await expect(card.getByTestId('choice-counter')).toHaveText('2/2');
  await expect(card).toContainText('Gửi qua kênh nào?');
  await expect(card.getByRole('button', { name: 'Tiếp' })).toBeDisabled();

  await card.getByRole('checkbox', { name: /Email/ }).check();
  await card.getByRole('checkbox', { name: 'Khác', exact: true }).check();
  await card.getByRole('textbox', { name: 'Câu trả lời khác' }).fill('Nhóm Zalo (E2E)');
  await page.screenshot({ path: testInfo.outputPath('2-question-2.png'), fullPage: true });

  // Quay lại vẫn giữ lựa chọn của câu 1.
  await card.getByRole('button', { name: 'Quay lại' }).click();
  await expect(card.getByRole('button', { name: /Tài xế/ })).toHaveAttribute('aria-pressed', 'true');
  await card.getByRole('button', { name: 'Tiếp' }).click();
  await expect(card.getByRole('checkbox', { name: /Email/ })).toBeChecked();
  await card.getByRole('button', { name: 'Tiếp' }).click();

  await expect(card).toContainText('Xem lại câu trả lời');
  await expect(card.getByTestId('choice-review-line')).toHaveCount(2);
  await page.screenshot({ path: testInfo.outputPath('3-review.png'), fullPage: true });

  const replies = page.waitForRequest((request) => request.method() === 'POST' && /\/runs\/[^/]+\/replies$/.test(request.url()));
  await card.getByRole('button', { name: 'Gửi' }).click();
  expect((await replies).postDataJSON()).toMatchObject({
    choice_answers: [{ question_index: 0, selected: [0] }, { question_index: 1, selected: [0], other_text: 'Nhóm Zalo (E2E)' }],
  });

  await expect(page.getByText('Đối tượng: Tài xế')).toBeVisible();
  await expect(page.getByText('Kênh: Email, Nhóm Zalo (E2E)')).toBeVisible();
  await expect(page.getByRole('article', { name: AGENT_MESSAGE }).filter({ hasText: 'Đã nhận đối tượng và kênh (E2E).' }))
    .toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('4-answered.png'), fullPage: true });
});
