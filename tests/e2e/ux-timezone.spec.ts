import { expect, test } from '@playwright/test';
import { signIn } from './support/ux';
import { apiAs, startConversation } from './support/workspace';

/**
 * Spec 140 §8c (north-star ST-3): múi giờ riêng trong Tùy chọn, lưu ở server; giờ của tin nhắn và giờ mặc định của lịch chạy
 * mới theo múi giờ đó. Trình duyệt test chạy theo múi giờ của máy (UTC trong container), nên giờ Tokyo (UTC+9) khác giờ máy.
 */
const MANAGER = 'user-sample-manager';
const tokyoClock = (at: Date) => new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Tokyo', hour: '2-digit', minute: '2-digit',
  hourCycle: 'h23' }).format(at);

test.afterEach(async () => {
  // DB E2E dùng chung: trả múi giờ của người mẫu về "theo trình duyệt".
  const api = await apiAs(MANAGER);
  const prefs = await (await api.get('me/preferences')).json();
  if (prefs.timezone) {
    await api.put('me/preferences', { data: { expected_version: prefs.version, timezone: '' },
      headers: { 'Idempotency-Key': crypto.randomUUID() } });
  }
  await api.dispose();
});

test('múi giờ riêng: chọn trong Tùy chọn, lưu ở tài khoản, giờ tin nhắn và lịch chạy mới theo múi giờ đó @goal:E1 @ns:ST-3', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await signIn(page, MANAGER);
  await page.goto('/settings/preferences');
  const zone = page.getByRole('combobox', { name: 'Múi giờ' });
  await expect(zone).toBeEnabled();
  await expect(zone).toHaveValue('');
  await expect(zone.locator('option').first()).toHaveText(/^Theo trình duyệt \(/);
  await zone.selectOption('Asia/Tokyo');
  await expect(page.getByTestId('time-zone-now')).toContainText('(UTC+9)');

  // Lưu ở server: tải lại vẫn là Asia/Tokyo; API trả cùng giá trị.
  await expect.poll(async () => {
    const api = await apiAs(MANAGER);
    const value = (await (await api.get('me/preferences')).json()).timezone;
    await api.dispose();
    return value;
  }).toBe('Asia/Tokyo');
  await page.reload();
  await expect(page.getByRole('combobox', { name: 'Múi giờ' })).toHaveValue('Asia/Tokyo');

  // Giờ ở đầu tin nhắn theo giờ Tokyo, không theo giờ của máy.
  const before = new Date();
  await startConversation(page, 'Kiểm tra giờ hiển thị (TZ-E2E).', 'sample-orchestrator');
  const after = new Date(Date.now() + 60_000);
  const mine = page.getByRole('article').filter({ hasText: 'Kiểm tra giờ hiển thị (TZ-E2E).' }).first();
  // Tin đang gửi chưa có giờ; giờ hiện khi server đã lưu tin.
  await expect(mine).toContainText(/\d{2}:\d{2}/);
  const header = await mine.innerText();
  expect([tokyoClock(before), tokyoClock(after)].some((clock) => header.includes(clock)), header).toBe(true);

  // Lịch chạy mới mặc định theo múi giờ đã chọn.
  await page.getByRole('button', { name: 'Xem hồ sơ Điều phối rà soát kho' }).first().click();
  await page.getByRole('tab', { name: 'Routine' }).click();
  const panel = page.getByRole('region', { name: 'Routine của bạn' });
  await panel.getByRole('button', { name: 'Tạo routine' }).click();
  await expect(panel.getByLabel('Múi giờ')).toHaveValue('Asia/Tokyo');
});
