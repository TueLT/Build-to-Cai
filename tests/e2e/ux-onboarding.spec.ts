import { expect, test } from '@playwright/test';
import { asNewcomer, signIn } from './support/ux';

/**
 * Spec 140 §1 (D1–D3, D19; north-star ON-2, ON-3, ON-4, ON-5, ON-8): Trang chính của người mới có thẻ "Bắt đầu với cAI"
 * (gặp đội: mỗi agent một nút; các bước tính từ dữ liệu thật), mở hội thoại với agent thì agent tự giới thiệu và gợi ý việc
 * đầu tiên từ Template (`starters` của `sample-orchestrator` trong fixture `_sample`). Bấm gợi ý chỉ điền ô nhập.
 *
 * DB E2E dùng chung giữa các spec nên người mẫu có thể đã có hội thoại, việc xong hay preference: test giả lập "người mới"
 * bằng `asNewcomer`.
 */
const MANAGER = 'user-sample-manager';

test('người mới: thẻ Bắt đầu, gặp đội, agent tự giới thiệu và gợi ý việc đầu tiên',
  { tag: ['@goal:E1', '@ns:ON-2', '@ns:ON-3', '@ns:ON-4', '@ns:ON-5', '@ns:ON-8'] }, async ({ page }) => {
    await asNewcomer(page);
    await signIn(page, MANAGER);
    const card = page.getByRole('region', { name: 'Bắt đầu với cAI' });
    await expect(card).toBeVisible();
    await expect(card.getByText(/^Đã xong 0\/\d bước$/)).toBeVisible();
    await expect(card.getByText('Gặp đội của bạn')).toBeVisible();
    await expect(card.getByText('Chọn cách agent xin duyệt trước khi hành động')).toBeVisible();

    await card.getByRole('button', { name: 'Bắt đầu với Điều phối rà soát kho' }).click();
    await expect(page).toHaveURL(/\/conversations\/new$/);
    await expect(page.getByTestId('empty-intro')).toContainText('Việc tôi làm: Phân rã yêu cầu');
    const suggestions = page.getByRole('group', { name: 'Gợi ý để bắt đầu' });
    await suggestions.getByRole('button', { name: 'Mặt hàng nào sắp hết hàng?' }).click();
    await expect(page.getByRole('combobox', { name: 'Nhập yêu cầu gửi cho agent…' })).toHaveValue('Mặt hàng nào sắp hết hàng?');

    // Ẩn thẻ: nhớ theo người, mở lại Trang chính vẫn ẩn.
    await page.goto('/workspace');
    await card.getByRole('button', { name: 'Ẩn thẻ Bắt đầu' }).click();
    await expect(card).toHaveCount(0);
    await page.reload();
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
    await expect(card).toHaveCount(0);
    await page.unrouteAll({ behavior: 'ignoreErrors' });
  });

test('agent không khai starters: gợi ý là skill đang bind, điền sẵn lệnh /skill', { tag: ['@ns:ON-4'] }, async ({ page }) => {
  await asNewcomer(page);
  await signIn(page, MANAGER);
  // Agent phân tích (bind skill `stock-review`) không khai `starters`: gợi ý lấy từ skill.
  await page.getByRole('region', { name: 'Bắt đầu với cAI' })
    .getByRole('button', { name: 'Bắt đầu với Phân tích số liệu kho' }).click();
  await expect(page).toHaveURL(/\/conversations\/new$/);
  const suggestions = page.getByRole('group', { name: 'Gợi ý để bắt đầu' });
  await expect(suggestions.getByRole('button')).toHaveCount(1);
  await suggestions.getByRole('button').click();
  await expect(page.getByRole('combobox', { name: 'Nhập yêu cầu gửi cho agent…' })).toHaveValue('/stock-review ');
  await page.unrouteAll({ behavior: 'ignoreErrors' });
});
