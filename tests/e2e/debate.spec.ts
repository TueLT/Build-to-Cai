import { expect, test } from '@playwright/test';
import { apiAs, loginAs, startConversation } from './support/workspace';

/**
 * Spec 019 (`_sample_debate`): moderator mở tranh luận → platform chạy vòng 1, 2 (đồng thuận ở vòng 2) →
 * tổng hợp hiện mặc định, mở rộng xem theo vòng → requester phân xử bằng lựa chọn trong chat → moderator
 * tiếp tục. Model scripted: tests/e2e/model-scripts/debate.json (không phải bằng chứng chất lượng tranh luận).
 */
test('tranh luận có điều phối tới lúc requester phân xử', async ({ page }) => {
  await loginAs(page, 'user-debate-owner');
  await startConversation(page, 'Giúp tôi cân nhắc phương án A và B.', 'debate-moderator');

  const debate = page.getByRole('region', { name: /^Tranh luận: Nên chọn phương án A hay B/ });
  await expect(debate.getByTestId('debate-status')).toHaveText('Chờ bạn phân xử', { timeout: 60_000 });
  // Đang chờ phân xử thì tranh luận luôn hiện; mở khối hoạt động để vẫn thấy tranh luận sau khi phân xử xong.
  await page.getByTestId('activity-summary').first().click();
  // Tổng hợp của moderator hiện mặc định; lập luận theo vòng ẩn cho tới khi mở rộng (D5).
  await expect(debate).toContainText('Chạy thử phương án A trước, đánh giá lại khi khối lượng tăng (E2E)');
  await expect(debate).toContainText('Các bên đã đồng thuận');
  await expect(debate).not.toContainText('Bên A: phương án A triển khai nhanh (E2E vòng 1)');
  await debate.getByRole('button', { name: 'Xem tranh luận (2 vòng)' }).click();
  await expect(debate.getByRole('listitem', { name: /Bên ủng hộ phương án A — Vòng 1/ }))
    .toContainText('Bên A: phương án A triển khai nhanh (E2E vòng 1)');
  await expect(debate.getByRole('listitem', { name: /Bên ủng hộ phương án B — Vòng 2/ }))
    .toContainText('Bên B: đồng ý A cho giai đoạn đầu (E2E vòng 2)');
  await expect(debate).toContainText('Moderator đánh giá: còn bất đồng · Còn bất đồng: Chi phí dài hạn (E2E)');

  // Đồng thuận ở vòng 2/3 nên còn được thêm vòng; requester chọn một bên.
  const judge = debate.getByRole('group', { name: 'Phân xử tranh luận' });
  await expect(judge.getByRole('button', { name: 'Thêm một vòng' })).toBeEnabled();
  await judge.getByRole('button', { name: 'Chọn lập luận của Bên ủng hộ phương án A' }).click();

  await expect(page.getByText(/Đã ghi nhận phân xử của bạn: side option-a-advocate/)).toBeVisible();
  await expect(debate.getByTestId('debate-status')).toHaveText('Đã kết thúc');
  await expect(debate.getByRole('group', { name: 'Phân xử tranh luận' })).toHaveCount(0);

  // API: cấu trúc tranh luận theo quyền đọc run của requester.
  const api = await apiAs('user-debate-owner');
  const conversations = await (await api.get('conversations')).json();
  const requests = await (await api.get(`conversations/${conversations.items[0].conversation_id}/requests`)).json();
  const view = await (await api.get(`runs/${requests.items[0].run_id}/debate`)).json();
  expect(view.rounds.map((round: { round: number }) => round.round)).toEqual([1, 2]);
  expect(view.judgments[0]).toMatchObject({ choice: 'side', participant_id: 'option-a-advocate' });
  await api.dispose();
});
