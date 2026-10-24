import { expect, test } from '@playwright/test';
import { composer, newConversation } from './support/workspace';
import { signIn } from './support/ux';

/**
 * Spec 140 D14, D19 (north-star CV-2, CV-4): dán ảnh/tệp vào ô nhập để đính kèm; đọc chính tả bằng nhận dạng giọng nói
 * của trình duyệt. Nhận dạng giọng nói được giả trong trang (init script): test tự bắn chữ tạm và câu đã chốt như trình
 * duyệt, không cần micro.
 */
const MANAGER = 'user-sample-manager';
/** PNG 1×1 thật (backend kiểm nội dung đúng đuôi). */
const PNG_BASE64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==';

test('dán ảnh chụp màn hình và tệp vào ô nhập thì thành file đính kèm @goal:E1 @ns:CV-2', async ({ page }) => {
  await signIn(page, MANAGER);
  await newConversation(page, 'sample-orchestrator');
  await composer(page).focus();
  await composer(page).evaluate((element, png) => {
    const bytes = Uint8Array.from(atob(png), (char) => char.charCodeAt(0));
    const data = new DataTransfer();
    data.items.add(new File([bytes], 'image.png', { type: 'image/png' }));
    data.items.add(new File(['kho,so_luong\nkho-a,10\n'], 'ton-kho.csv', { type: 'text/csv' }));
    element.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }));
  }, PNG_BASE64);

  const chips = page.getByTestId('attachment-chip');
  await expect(chips).toHaveCount(2);
  // Ảnh dán từ clipboard có tên chung "image.png": đổi thành tên theo giờ dán.
  await expect(chips.filter({ hasText: /pasted-\d{8}-\d{6}\.png/ })).toContainText(/\d+ B/);
  await expect(chips.filter({ hasText: 'ton-kho.csv' })).toContainText('22 B');
  await expect(chips.filter({ hasText: 'image.png' })).toHaveCount(0);
  await expect(page).toHaveURL(/\/conversations\/(?!new)[^/]+$/);
  await expect(chips.filter({ hasText: /chỉ nhận|không đúng định dạng/ })).toHaveCount(0);
});

test('đọc chính tả: nút micro ở Trang chính và hội thoại, chữ tạm hiện mờ, câu chốt vào ô nhập, Ctrl+D bật tắt @goal:E1 @ns:CV-4', async ({ page }) => {
  await page.addInitScript(() => {
    type Handler<T> = ((event: T) => void) | null;
    const sessions: FakeRecognition[] = [];
    class FakeRecognition {
      lang = '';
      continuous = false;
      interimResults = false;
      onresult: Handler<unknown> = null;
      onerror: Handler<{ error: string }> = null;
      onend: (() => void) | null = null;
      active = false;
      start() { this.active = true; sessions.push(this); }
      stop() { this.active = false; this.onend?.(); }
      abort() { this.active = false; this.onend?.(); }
    }
    const speech = window as unknown as Record<string, unknown>;
    speech.SpeechRecognition = FakeRecognition;
    speech.webkitSpeechRecognition = FakeRecognition;
    speech.__speech = {
      current: () => sessions.filter((session) => session.active).at(-1) ?? null,
      say(text: string, final: boolean) {
        const session = sessions.filter((item) => item.active).at(-1);
        session?.onresult?.({ resultIndex: 0, results: [{ isFinal: final, 0: { transcript: text } }] });
      },
    };
  });
  type Speech = { current: () => { lang: string; active: boolean } | null; say: (text: string, final: boolean) => void };
  const say = (text: string, final: boolean) => page.evaluate(([t, f]) => (
    (window as unknown as { __speech: Speech }).__speech.say(t as string, f as boolean)), [text, final] as const);
  const session = () => page.evaluate(() => (window as unknown as { __speech: Speech }).__speech.current());

  await signIn(page, MANAGER);
  // Trang chính: ô giao việc cũng có micro.
  await expect(page.getByRole('region', { name: 'Giao việc' }).getByRole('button', { name: 'Đọc chính tả' })).toBeVisible();

  await newConversation(page, 'sample-orchestrator');
  const mic = page.getByRole('button', { name: 'Đọc chính tả' });
  await expect(mic).toHaveAttribute('title', /trình duyệt xử lý, cAI không lưu âm thanh/);
  await composer(page).fill('Nhờ');
  await mic.click();
  expect(await session()).toMatchObject({ lang: 'vi-VN', active: true });
  const preview = page.getByTestId('dictation-preview');
  await expect(preview).toHaveText('Đang nghe… hãy nói');
  await expect(page.getByRole('button', { name: 'Dừng đọc chính tả' })).toHaveAttribute('aria-pressed', 'true');
  await say('tóm tắt báo', false);
  await expect(preview).toHaveText('tóm tắt báo');
  await say('tóm tắt báo cáo tuần', true);
  await expect(composer(page)).toHaveValue('Nhờ tóm tắt báo cáo tuần');
  await expect(composer(page)).toBeFocused();

  // Ctrl+D trong ô nhập: tắt rồi bật lại; gửi tin thì dừng nghe.
  await composer(page).press('Control+d');
  await expect(preview).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Đọc chính tả' })).toHaveAttribute('aria-pressed', 'false');
  await composer(page).press('Control+d');
  await expect(preview).toBeVisible();
  await composer(page).press('Enter');
  await expect(page).toHaveURL(/\/conversations\/(?!new)[^/]+$/);
  await expect(preview).toHaveCount(0);
  expect(await session()).toBeNull();
  await expect(page.getByRole('article').filter({ hasText: 'Nhờ tóm tắt báo cáo tuần' }).first()).toBeVisible();

  // Bảng phím tắt có dòng đọc chính tả.
  await page.locator('main#main').click({ position: { x: 5, y: 5 } });
  await page.keyboard.press('?');
  await expect(page.getByRole('dialog', { name: 'Phím tắt' })).toContainText('Bật/tắt đọc chính tả');
});
