import { request, type Locator, type Page } from '@playwright/test';
import { expect, t, tKey, tPattern, test } from './support/journey';
import { signIn } from './support/ux';
import { apiAs, openAgentConfig, startConversation } from './support/workspace';

/**
 * Máy tính của agent (Spec 170–172, journey J8). Template fixture `_sample_computer`: agent `web-agent` có trình duyệt
 * riêng (backend local, Chromium thật); model scripted `tests/e2e/model-scripts/computer.json` đi từng bước trên site
 * fixture tổng hợp `shop.localhost:<cổng>` (tools/e2e/computer_site.py, cổng `CAI_E2E_COMPUTER_SITE_PORT`, mặc định 8779). Test đọc nhật ký request của site để kiểm "gửi
 * đúng một lần, sau khi duyệt" và "đăng nhập do người làm".
 *
 * Hai test J8 (desktop và điện thoại) là hành trình của check E2: chữ giao diện qua `t()`/`tKey()`/`tPattern()` (journey.ts)
 * để chạy ở bốn project của `npm run test:e2e:journeys`. Tin của model scripted, lý do model đưa, tên agent và chữ của site
 * fixture là dữ liệu, giữ nguyên. Bản desktop (chuột, khung Máy tính cạnh hội thoại) gắn `@desktop-only`; bản điện thoại
 * (tự đặt viewport, chạm và bàn phím ảo, khung phủ cả màn hình) gắn `@phone-only`. Các test còn lại chỉ chạy ở project
 * mặc định (tiếng Việt, desktop).
 */
const OWNER = 'user-computer-owner';
const ADMIN = 'user-computer-admin';
const AGENT = 'web-agent';
/** Đường điều khiển của site fixture (nhật ký request, làm hết hạn phiên); trình duyệt của agent mở `shop.localhost`. */
const SITE_PORT = process.env.CAI_E2E_COMPUTER_SITE_PORT ?? '8779';
const SITE_CONTROL = `http://127.0.0.1:${SITE_PORT}`;
const PASSWORD = 'dung-mat-khau';

interface SiteRequest {
  method: string;
  path: string;
  form: Record<string, unknown>;
  user: string | null;
}

async function siteRequests(): Promise<SiteRequest[]> {
  const api = await request.newContext();
  const response = await api.get(`${SITE_CONTROL}/_requests`);
  expect(response.ok()).toBeTruthy();
  const items = (await response.json()) as SiteRequest[];
  await api.dispose();
  return items;
}

/** Request của site từ mốc `since` (độ dài nhật ký lúc bắt đầu) theo phương thức và đường dẫn. */
async function siteCalls(since: number, method: string, path: string): Promise<SiteRequest[]> {
  return (await siteRequests()).slice(since).filter((item) => item.method === method && item.path === path);
}

async function expireSiteSessions(): Promise<void> {
  const api = await request.newContext();
  expect((await api.post(`${SITE_CONTROL}/_expire`)).status()).toBe(204);
  await api.dispose();
}

/** Thanh bên → agent "Trợ lý web" → cuộc trò chuyện mới → gửi tin. Điện thoại mở menu trước. */
async function startChat(page: Page, text: string, { phone = false } = {}): Promise<void> {
  if (phone) await page.getByRole('button', { name: t('Mở menu') }).tap();
  await startConversation(page, text, AGENT);
}

/**
 * Mở yêu cầu duyệt đang chờ (mặc định từ dòng việc trên dải của hội thoại, hoặc bằng `open`, vd. nhãn "Cần bạn" của khung
 * Máy tính); trả về dialog và thẻ máy tính trong đó.
 */
async function openStep(page: Page, kind: 'sign_in' | 'action',
  open: () => Promise<void> = () => page.getByRole('button', { name: t('Xem & duyệt'), exact: true }).click({ timeout: 5_000 }),
): Promise<{ dialog: Locator; step: Locator }> {
  const dialog = page.getByRole('dialog', { name: tKey('approval.panel.title') });
  const step = dialog.getByTestId('computer-step');
  // Dải của hội thoại cập nhật theo nhịp đọc: ngay sau một quyết định nút có thể còn trỏ yêu cầu vừa duyệt.
  await expect(async () => {
    // Máy bận: cú bấm của lần thử trước có thể đã mở dialog rồi mới hết giờ; dialog còn mở thì che nút mở ở lần sau.
    if (await dialog.isVisible()) await dialog.getByRole('button', { name: t('Đóng') }).first().click();
    await open();
    const pending = dialog.getByRole('radio').first();
    const ready = await step.and(page.locator(`[data-kind="${kind}"]`)).waitFor({ timeout: 8_000 })
      .then(() => pending.waitFor({ timeout: 2_000 })).then(() => true, () => false);
    if (!ready) {
      await dialog.getByRole('button', { name: t('Đóng') }).first().click();
      throw new Error(`chưa có yêu cầu duyệt ${kind} đang chờ`);
    }
  }).toPass({ timeout: 90_000, intervals: [1_000, 2_000] });
  return { dialog, step };
}

async function decide(dialog: Locator, choice: string, submit: string): Promise<void> {
  // Tên của lựa chọn gồm nhãn và gợi ý ("Cho phép Agent làm…"); neo đầu chuỗi để "Cho phép" không khớp "Không cho phép".
  await dialog.getByRole('radio', { name: new RegExp(`^${choice}`) }).check();
  await dialog.getByRole('button', { name: submit, exact: true }).click();
  await expect(dialog.getByRole('radio')).toHaveCount(0);
  await dialog.getByRole('button', { name: t('Đóng') }).first().click();
  await expect(dialog).toBeHidden();
}

function answer(page: Page, text: string): Locator {
  return page.getByRole('article', { name: tPattern('Tin nhắn từ {{name}}', {}, { start: true }) }).filter({ hasText: text });
}

/** Khung hình đã vẽ: canvas nhận kích thước viewport của phiên khi khung JPEG đầu tiên tới. */
async function expectFrames(live: Locator): Promise<void> {
  await expect(live).toHaveAttribute('data-status', 'live', { timeout: 30_000 });
  await expect.poll(() => live.getByTestId('computer-screen').evaluate((canvas: HTMLCanvasElement) => canvas.width),
    { timeout: 20_000 }).toBeGreaterThan(300);
}

/** Nút bấm được: điểm giữa của nó nằm trong màn hình và không bị phần khác (thanh bên, chân hộp thoại) đè lên. */
async function expectUncovered(locator: Locator): Promise<void> {
  await expect.poll(() => locator.evaluate((element) => {
    const box = element.getBoundingClientRect();
    const hit = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
    return hit !== null && element.contains(hit);
  })).toBe(true);
}

/** Phiên máy tính của người hiện tại (API, cùng quyền như UI). */
async function mySessions(principal: string) {
  const api = await apiAs(principal);
  const body = await (await api.get('computer/sessions')).json() as {
    items: { session_id: string; agent_id: string; status: string; url: string | null }[];
  };
  await api.dispose();
  return body.items.filter((item) => item.agent_id === AGENT);
}

test.describe.configure({ mode: 'serial' });

/**
 * Máy tính local (`sessiond`: Chromium trong bubblewrap, Xvfb) chỉ chạy trên Linux (Spec 170 §3); máy dev Windows/macOS bỏ
 * các test cần máy tính. Test chỉ dùng trang cấu hình agent vẫn chạy.
 */
function needsComputer(): void {
  test.skip(process.platform !== 'linux', 'Máy tính của agent (sessiond) chỉ chạy trên Linux');
}

test('J8: agent làm trên site, người xem trực tiếp, tiếp quản để đăng nhập, trả quyền và duyệt bước gửi', {
  tag: ['@goal:J8', '@goal:G3', '@goal:G4', '@ns:PC-1', '@ns:PC-2', '@ns:PC-6', '@ns:PC-15', '@desktop-only'],
}, async ({ page }, testInfo) => {
  needsComputer();
  test.setTimeout(240_000);
  const email = `an.${Date.now()}@shop.example`;
  const mark = (await siteRequests()).length;
  await signIn(page, OWNER);
  await startChat(page, 'Gửi liên hệ cho cửa hàng mẫu; nhờ tôi đăng nhập trước (J8-GUI).');

  // Xem trực tiếp: dòng "đang dùng máy tính" trên dải của hội thoại mở khung Máy tính cạnh hội thoại.
  await page.getByTestId('live-computer').click({ timeout: 60_000 });
  const panel = page.getByTestId('computer-panel');
  const watch = panel.getByTestId('computer-live');
  await expectFrames(watch);
  await expect(watch).toHaveAttribute('data-controller', 'agent');
  await expect(watch.getByTestId('computer-controller')).toHaveText(t('{{agent}} đang điều khiển', { agent: 'Trợ lý web' }));
  await page.screenshot({ path: testInfo.outputPath('j8-1-watch.png') });
  // Phóng to phủ cả thanh bên; live view không dựng lại (vẫn live, cùng khung hình).
  await panel.getByRole('button', { name: t('Phóng to') }).click();
  await expectUncovered(panel.getByRole('button', { name: t('Thu nhỏ') }));
  expect(await page.evaluate(() => !!document.elementFromPoint(60, 360)?.closest('[data-testid="computer-panel"]')))
    .toBe(true);
  await expect(watch).toHaveAttribute('data-status', 'live');
  await panel.getByRole('button', { name: t('Thu nhỏ') }).click();

  // Agent nhờ đăng nhập: thẻ "Cần bạn" với live view; tiếp quản và đăng nhập ngay trên màn hình của agent.
  const signInStep = await openStep(page, 'sign_in');
  await expect(signInStep.step.getByTestId('computer-step-site')).toHaveText('shop.localhost');
  await expect(signInStep.step).toContainText('Cửa hàng mẫu cần đăng nhập trước khi gửi liên hệ.');
  await signInStep.step.getByRole('button', { name: t('Tiếp quản để đăng nhập') }).click();
  const live = signInStep.step.getByTestId('computer-live');
  await expectFrames(live);
  await expect(live.getByTestId('computer-url')).toContainText('/login');
  await live.getByTestId('computer-take').click();
  await expect(live).toHaveAttribute('data-controller', 'user');
  await expect(live.getByTestId('computer-controller')).toHaveText(t('Bạn đang điều khiển'));
  await expectUncovered(live.getByTestId('computer-return'));
  // Chạm vào trang (vùng trống phía trên form) rồi Tab tới ô Email; chữ đi qua ô bàn phím, phím đặc biệt đi thẳng.
  await live.getByTestId('computer-screen').click({ position: { x: 300, y: 8 } });
  await page.keyboard.press('Tab');
  await page.keyboard.type(email);
  await page.keyboard.press('Tab');
  await page.keyboard.type(PASSWORD);
  await page.keyboard.press('Enter');
  await expect(live.getByTestId('computer-url')).toContainText('/account', { timeout: 20_000 });
  await page.screenshot({ path: testInfo.outputPath('j8-2-take-over-signed-in.png') });
  await live.getByTestId('computer-return').click();
  await expect(live).toHaveAttribute('data-controller', 'agent');
  await decide(signInStep.dialog, t('Xong, tiếp tục'), t('Xong, tiếp tục'));
  const logins = await siteCalls(mark, 'POST', '/login');
  expect(logins).toHaveLength(1);
  expect(logins[0].form.email).toBe(email);

  // Bước gửi form chờ duyệt: ảnh trang với khung phần tử sắp bấm, site, lý do. Chưa duyệt thì site chưa nhận gì.
  const submitStep = await openStep(page, 'action');
  await expect(submitStep.step).toContainText('“Gửi”');
  await expect(submitStep.step.getByTestId('computer-step-site')).toHaveText('shop.localhost');
  await expect(submitStep.step.getByTestId('computer-step-reason')).toHaveText(t('Nút này gửi form của trang.'));
  await expect(submitStep.step.getByTestId('computer-highlight')).toBeVisible({ timeout: 20_000 });
  expect(await siteCalls(mark, 'POST', '/contact')).toHaveLength(0);
  await page.screenshot({ path: testInfo.outputPath('j8-3-approve-submit.png') });
  await decide(submitStep.dialog, tKey('computer.choice.action.approve.label'), t('Cho phép bước này'));

  await expect(answer(page, 'Đã gửi form liên hệ trên cửa hàng mẫu (J8).')).toBeVisible({ timeout: 60_000 });
  const posts = await siteCalls(mark, 'POST', '/contact');
  expect(posts).toHaveLength(1);
  expect(posts[0].form.name).toBe('Nguyễn Văn Á');
  expect(posts[0].user).toBe(email); // gửi bằng phiên người vừa đăng nhập lúc tiếp quản

  // Hoạt động trên máy tính: bước của agent và của người, quyết định, ảnh sau từng bước.
  const trace = panel.getByTestId('computer-trace');
  await expect(trace.locator('[data-member="take_over"]')).toHaveCount(1, { timeout: 20_000 });
  await expect(trace.locator('[data-member="take_over"]')).toContainText(`${tKey('computer.trace.byYou')}${t('Tiếp quản máy tính')}`);
  await expect(trace.locator('[data-member="return_control"]')).toHaveCount(1);
  await expect(trace.locator('[data-member="request_sign_in"]')).toHaveAttribute('data-decision', 'approved');
  const submitted = trace.locator('[data-member="left_click"][data-decision="approved"]');
  await expect(submitted).toContainText(t('Bấm “{{target}}”', { target: 'Gửi' }));
  await expect(submitted).toContainText(t('Đã duyệt'));
  await expect(trace.locator('[data-member="navigate"]').first())
    .toContainText(t('Mở {{url}}', { url: `http://shop.localhost:${SITE_PORT}/contact` }));
  await expect(trace).not.toContainText(PASSWORD);
  await submitted.getByRole('button', { name: tPattern('Xem ảnh sau bước: {{step}}', {}, { start: true }) }).click();
  const shot = page.getByRole('dialog', { name: t('Bấm “{{target}}”', { target: 'Gửi' }) });
  await expect(shot.getByTestId('computer-screenshot')).toBeVisible({ timeout: 20_000 });
  await page.screenshot({ path: testInfo.outputPath('j8-4-trace-screenshot.png') });
  await shot.getByRole('button', { name: t('Đóng') }).first().click();

  // Model không bao giờ thấy chữ người gõ: không có trong hội thoại, trace hay transcript mà API trả.
  const api = await apiAs(OWNER);
  const conversationId = new URL(page.url()).pathname.split('/').pop()!;
  const messages = await (await api.get(`conversations/${conversationId}/messages`)).text();
  expect(messages).not.toContain(PASSWORD);
  const [session] = await mySessions(OWNER);
  const actions = await (await api.get(`computer/sessions/${session.session_id}/actions?limit=200`)).text();
  expect(actions).not.toContain(PASSWORD);
  expect(actions).not.toContain(email);
  await api.dispose();
});

test('đăng nhập riêng, lưu bảo mật; phiên giữ qua máy mới; site hết hạn phiên thì agent dừng hỏi, dùng mật khẩu đã lưu có xác nhận', {
  tag: ['@goal:G1', '@goal:G3', '@ns:PC-3', '@ns:PC-4', '@ns:PC-5', '@ns:CV-11'],
}, async ({ page }, testInfo) => {
  needsComputer();
  test.setTimeout(300_000);
  const email = `binh.${Date.now()}@shop.example`;
  let mark = (await siteRequests()).length;
  await signIn(page, OWNER);
  await startChat(page, 'Xem trang tài khoản của tôi trên cửa hàng mẫu (J8-RIENG).');

  // Form đăng nhập riêng trong thẻ: giá trị gõ thẳng vào trang, lưu bảo mật cho agent này trên site này.
  const signInStep = await openStep(page, 'sign_in');
  const form = signInStep.step.getByTestId('computer-sign-in');
  await expect(form).toContainText('Agent, hội thoại và nhật ký không bao giờ thấy chúng.');
  await form.getByLabel('Email').fill(email);
  await form.getByLabel('Mật khẩu', { exact: true }).fill(PASSWORD);
  await form.getByTestId('computer-save-login').check();
  await page.screenshot({ path: testInfo.outputPath('signin-1-private-form.png') });
  await form.getByTestId('computer-sign-in-submit').click();
  await expect(form).toContainText('Đã điền 2 ô và gửi đăng nhập. Đã lưu bảo mật.');
  await decide(signInStep.dialog, 'Xong, tiếp tục', 'Xong, tiếp tục');
  await expect(answer(page, 'Đã mở trang tài khoản sau khi bạn đăng nhập.')).toBeVisible({ timeout: 60_000 });
  const accounts = await siteCalls(mark, 'GET', '/account');
  expect(accounts.at(-1)?.user).toBe(email);
  const api = await apiAs(OWNER);
  const conversationId = new URL(page.url()).pathname.split('/').pop()!;
  expect(await (await api.get(`conversations/${conversationId}/messages`)).text()).not.toContain(PASSWORD);

  // Cài đặt › Máy tính của agent: mật khẩu đã lưu theo site và agent, chỉ hiện gợi ý tài khoản.
  await page.goto('/settings/computer');
  const saved = page.getByTestId('saved-logins');
  await expect(saved).toContainText('shop.localhost');
  await expect(saved).toContainText('Trợ lý web');
  await expect(saved).not.toContainText(email);
  await page.screenshot({ path: testInfo.outputPath('signin-2-saved-logins.png') });

  // Kết thúc phiên: hồ sơ (cookie) mã hoá vào kho; lần sau agent mở máy mới vẫn còn đăng nhập.
  const [first] = await mySessions(OWNER);
  await api.post(`computer/sessions/${first.session_id}/end`, { headers: { 'Idempotency-Key': crypto.randomUUID() } });
  await expect.poll(async () => (await mySessions(OWNER)).filter((item) => item.status === 'ready').length).toBe(0);
  mark = (await siteRequests()).length;
  await page.goto('/');
  await startChat(page, 'Mở trang tài khoản của tôi (J8-NHO).');
  await expect(answer(page, 'Đã mở trang tài khoản, vẫn đăng nhập.')).toBeVisible({ timeout: 60_000 });
  expect((await siteCalls(mark, 'GET', '/account')).at(-1)?.user).toBe(email);
  const second = (await mySessions(OWNER)).find((item) => item.status === 'ready');
  expect(second?.session_id).toBeTruthy();
  expect(second?.session_id).not.toBe(first.session_id);

  // Site làm hết hạn phiên: agent dừng và nhờ đăng nhập lại; mật khẩu đã lưu chỉ dùng sau khi người xác nhận.
  await expireSiteSessions();
  mark = (await siteRequests()).length;
  await page.goto('/');
  await startChat(page, 'Mở lại trang tài khoản của tôi (J8-HETHAN).');
  const again = await openStep(page, 'sign_in');
  await expect(again.step).toContainText('Phiên đăng nhập của cửa hàng mẫu đã hết hạn.');
  const reuse = again.step.getByTestId('computer-sign-in');
  await reuse.getByTestId('computer-saved-login').click();
  await expect(reuse.getByRole('group', { name: /^Điền mật khẩu đã lưu của/ })).toBeVisible();
  expect(await siteCalls(mark, 'POST', '/login')).toHaveLength(0); // chưa xác nhận thì chưa điền
  await page.screenshot({ path: testInfo.outputPath('signin-3-confirm-saved-login.png') });
  await reuse.getByTestId('computer-saved-login-confirm').click();
  await expect(reuse).toContainText('Đã điền 2 ô và gửi đăng nhập.');
  await decide(again.dialog, 'Xong, tiếp tục', 'Xong, tiếp tục');
  await expect(answer(page, 'Đã đăng nhập lại và mở trang tài khoản.')).toBeVisible({ timeout: 60_000 });
  const relogin = await siteCalls(mark, 'POST', '/login');
  expect(relogin).toHaveLength(1);
  expect(relogin[0].form.email).toBe(email);
  expect((await siteCalls(mark, 'GET', '/account')).at(-1)?.user).toBe(email);
  await api.dispose();
});

test('máy không phản hồi: trạng thái nối lại / không kết nối được, các bước sửa theo thứ tự, khôi phục', {
  tag: ['@ns:PC-8', '@ns:ER-4'],
}, async ({ page }, testInfo) => {
  needsComputer();
  test.setTimeout(180_000);
  // Đặt trước khi trang tải: websocket mở sau đó mới đi qua route; lúc đầu nối thẳng tới server.
  let broken = false;
  await page.routeWebSocket(/\/computer\/sessions\/[^/]+\/live/, (socket) => {
    if (broken) socket.close({ code: 1011, reason: 'test' });
    else socket.connectToServer();
  });
  await signIn(page, OWNER);
  // Phiên còn sống từ test trước (cùng agent, cùng người): mở từ dòng trên dải của một hội thoại mới.
  await startChat(page, 'Mở trang tài khoản của tôi (J8-NHO).');
  await expect(answer(page, 'Đã mở trang tài khoản, vẫn đăng nhập.')).toBeVisible({ timeout: 60_000 });
  await page.getByTestId('live-computer').click();
  const panel = page.getByTestId('computer-panel');
  const live = panel.getByTestId('computer-live');
  await expectFrames(live);

  // Luôn có trong khung: "Máy tính không phản hồi?" với Mở lại → Cập nhật → Khôi phục → Đặt lại.
  await panel.getByRole('button', { name: 'Máy tính không phản hồi?' }).click();
  await expect(panel.getByTestId('computer-fix-steps').getByRole('button'))
    .toHaveText(['Mở lại', 'Cập nhật', 'Khôi phục', 'Đặt lại']);

  // Live view mất kết nối: nối lại theo nhịp lùi rồi "Không kết nối được" với Thử lại đứng đầu.
  broken = true;
  await panel.getByTestId('computer-fix-reopen').click();
  await expect(live).toHaveAttribute('data-status', 'reconnecting', { timeout: 10_000 });
  await expect(live.getByTestId('computer-status')).toHaveText('Đang nối lại');
  await expect(live).toHaveAttribute('data-status', 'unreachable', { timeout: 40_000 });
  const fixes = live.getByTestId('computer-fix-steps');
  await expect(fixes.getByRole('button')).toHaveText(['Thử lại', 'Mở lại', 'Cập nhật', 'Khôi phục', 'Đặt lại']);
  await page.screenshot({ path: testInfo.outputPath('fix-1-unreachable.png') });
  broken = false;
  await fixes.getByTestId('computer-fix-retry').click();
  await expectFrames(live);

  // Khôi phục: tắt máy hiện tại; bước kế của agent mở máy mới (giữ đăng nhập).
  await panel.getByTestId('computer-fix-recover').click();
  await expect(live).toHaveAttribute('data-status', 'ended', { timeout: 20_000 });
  await expect(live.getByTestId('computer-status')).toHaveText('Đã kết thúc');
  // Phiên đã kết thúc: không còn gì để sửa, chỉ còn lời nhắn phiên mới sẽ mở.
  await expect(panel.getByText('Lần sau Trợ lý web cần máy tính, một phiên mới sẽ mở.')).toBeVisible({ timeout: 10_000 });
  await expect(panel.getByRole('button', { name: 'Máy tính không phản hồi?' })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('fix-2-recovered.png') });
});

test('quản trị: chính sách mạng chặn site của agent, xem và đặt lại máy tính cùng mật khẩu đã lưu của người dùng', {
  tag: ['@goal:G5', '@ns:AD-7', '@ns:AD-10', '@ns:PC-7'],
}, async ({ page }, testInfo) => {
  needsComputer();
  test.setTimeout(180_000);
  await signIn(page, ADMIN);
  await page.goto('/settings/computer-network');
  const deny = page.getByTestId('computer-policy-deny');
  await deny.fill('shop.localhost');
  await page.getByTestId('computer-policy-save').click();
  await expect(page.getByText('Đã lưu chính sách mạng.')).toBeVisible();
  await page.reload();
  await expect(page.getByTestId('computer-policy-deny')).toHaveValue('shop.localhost');
  await page.screenshot({ path: testInfo.outputPath('admin-1-network-policy.png') });

  // Agent mở site bị chặn: không request nào tới site, trace ghi "Bị chặn" với lý do.
  const mark = (await siteRequests()).length;
  try {
    await page.goto('/');
    await startChat(page, 'Mở cửa hàng mẫu (J8-CHAN).');
    await expect(answer(page, 'Trang bị chặn theo chính sách mạng của tổ chức.')).toBeVisible({ timeout: 60_000 });
    expect((await siteRequests()).length).toBe(mark);
    await page.getByTestId('live-computer').click();
    const blocked = page.getByTestId('computer-trace').locator('[data-member="navigate"][data-decision="blocked"]');
    await expect(blocked).toContainText('Site nằm trong danh sách chặn của tổ chức.', { timeout: 20_000 });
    await expectFrames(page.getByTestId('computer-panel').getByTestId('computer-live'));
    await page.screenshot({ path: testInfo.outputPath('admin-2-blocked-in-trace.png') });
  } finally {
    await page.goto('/settings/computer-network');
    await page.getByTestId('computer-policy-deny').fill('');
    await page.getByTestId('computer-policy-save').click();
    await expect(page.getByText('Đã lưu chính sách mạng.')).toBeVisible();
  }

  // Máy tính của agent trong org (mọi người) và đặt lại máy của một người, xoá cả mật khẩu đã lưu (mật khẩu do test
  // đăng nhập riêng ở trên lưu: file chạy tuần tự).
  await expect(page.getByTestId('org-computers')).toContainText('Trợ lý web');
  const owner = await apiAs(OWNER);
  expect(((await (await owner.get('computer/saved-logins')).json()) as { items: unknown[] }).items.length).toBeGreaterThan(0);
  await page.getByTestId('admin-reset-agent').selectOption(AGENT);
  await page.getByRole('combobox', { name: 'Cho', exact: true }).selectOption(OWNER);
  await page.getByLabel('Xoá cả mật khẩu đã lưu cho agent này').check();
  await page.getByRole('button', { name: 'Đặt lại', exact: true }).click();
  await expect(page.getByTestId('admin-reset-confirm')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('admin-3-reset-confirm.png'), animations: 'disabled' });
  await page.getByTestId('admin-reset-confirm').click();
  await expect.poll(async () => ((await (await owner.get('computer/saved-logins')).json()) as { items: unknown[] }).items)
    .toHaveLength(0);
  expect((await mySessions(OWNER)).filter((item) => item.status === 'ready')).toHaveLength(0);
  await owner.dispose();
});

test('người không phải admin: không có mục Mạng máy tính agent, Cài đặt không gọi thử chính sách mạng', async ({ page }) => {
  // Mục hiện theo cờ `computer_policy` của GET /me/access (Spec 140 PR 8b): không request nào tới /computer/policy, nên
  // console không có 403 khi mở app hay Cài đặt.
  const probes: string[] = [];
  page.on('request', (item) => { if (item.url().includes('/computer/policy')) probes.push(item.url()); });
  await signIn(page, OWNER);
  await page.goto('/settings/computer');
  await expect(page.getByRole('region', { name: 'Máy tính đang chạy' })).toBeVisible();
  await expect(page.getByText('Máy tính của agent', { exact: true }).first()).toBeVisible();
  await expect(page.getByText('Mạng máy tính agent', { exact: true })).toHaveCount(0);
  await page.goto('/settings/computer-network');
  await expect(page).not.toHaveURL(/computer-network/);
  expect(probes).toEqual([]);
});

test('cấu hình agent: agent có máy tính mặc định 80 lượt, nâng được tới trần platform', async ({ page }, testInfo) => {
  // Spec 170 §13: agent có tool `browser` dùng trần máy tính (80 lượt, 2.000.000 token) khi Template không khai `budget`;
  // thanh trượt tới trần platform (120 lượt). Không lưu: chỉ kiểm hiển thị và nâng trên form.
  await signIn(page, OWNER);
  const form = await openAgentConfig(page, 'Trợ lý web');
  const limits = form.getByRole('region', { name: 'Giới hạn một lần chạy' });
  const steps = limits.getByLabel('Số lượt gọi model tối đa', { exact: true });
  await expect(steps).toBeDisabled();
  await expect(steps).toHaveAttribute('aria-valuetext', 'Mặc định: 80 lượt');
  await expect(steps).toHaveAttribute('max', '120');
  await expect(limits.getByLabel('Token tối đa (vào + ra)', { exact: true }))
    .toHaveAttribute('aria-valuetext', 'Mặc định: 2.000.000 token');
  await limits.getByRole('checkbox', { name: 'Dùng mức mặc định (80 lượt)' }).uncheck();
  await expect(steps).toBeEnabled();
  await steps.fill('120');
  await expect(steps).toHaveAttribute('aria-valuetext', '120 lượt');
  await limits.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('config-1-computer-run-limits.png') });
});

test.describe('điện thoại', () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });

  test('J8 trên điện thoại: xem, tiếp quản bằng chạm và bàn phím ảo, duyệt bước gửi', {
    tag: ['@goal:J8', '@goal:E2', '@ns:MO-3', '@ns:PC-2', '@phone-only'],
  }, async ({ page }, testInfo) => {
    needsComputer();
    test.setTimeout(240_000);
    const email = `chi.${Date.now()}@shop.example`;
    const mark = (await siteRequests()).length;
    await signIn(page, OWNER);
    await startChat(page, 'Gửi liên hệ cho cửa hàng mẫu từ điện thoại (J8-GUI).', { phone: true });

    // Thẻ nhờ đăng nhập trên điện thoại: tiếp quản, chạm vào trang, gõ bằng bàn phím của máy tính agent.
    const signInStep = await openStep(page, 'sign_in');
    await signInStep.step.getByRole('button', { name: t('Tiếp quản để đăng nhập') }).tap();
    const live = signInStep.step.getByTestId('computer-live');
    await expectFrames(live);
    await live.getByTestId('computer-take').tap();
    await expect(live).toHaveAttribute('data-controller', 'user');
    await expectUncovered(live.getByTestId('computer-return')); // trước nằm dưới chân hộp thoại
    await live.getByTestId('computer-screen').tap({ position: { x: 100, y: 3 } });
    await live.getByTestId('computer-keyboard-button').tap();
    await page.keyboard.press('Tab');
    await page.keyboard.type(email);
    await page.keyboard.press('Tab');
    await page.keyboard.type(PASSWORD);
    await page.keyboard.press('Enter');
    await expect(live.getByTestId('computer-url')).toContainText('/account', { timeout: 20_000 });
    await page.screenshot({ path: testInfo.outputPath('phone-1-take-over.png') });
    await live.getByTestId('computer-return').tap();
    await expect(live).toHaveAttribute('data-controller', 'agent');
    await decide(signInStep.dialog, t('Xong, tiếp tục'), t('Xong, tiếp tục'));

    // Xem trực tiếp trên điện thoại: khung Máy tính phủ toàn màn hình (không có nút phóng to); bước gửi đang chờ mở thẳng
    // từ nhãn "Cần bạn" của khung, không phải đóng khung để tới nút "Xem & duyệt" của hội thoại.
    // Dòng "đang dùng máy tính" trên màn hẹp: nhãn và "Xem" xuống hàng thay vì bị cắt ngoài mép phải.
    await expectUncovered(page.getByTestId('live-computer').getByText(tKey('computer.strip.watch'), { exact: true }));
    await page.getByTestId('live-computer').tap();
    const panel = page.getByTestId('computer-panel');
    await expectFrames(panel.getByTestId('computer-live'));
    const box = await panel.boundingBox();
    expect(box?.width).toBeGreaterThan(380);
    await expect(panel.getByRole('button', { name: t('Phóng to') })).toBeHidden();
    await page.screenshot({ path: testInfo.outputPath('phone-2-watch.png') });
    const submitStep = await openStep(page, 'action',
      () => panel.getByRole('button', { name: t('Cần bạn: mở yêu cầu đang chờ') }).tap({ timeout: 5_000 }));
    await expect(submitStep.step.getByTestId('computer-highlight')).toBeVisible({ timeout: 20_000 });
    await page.screenshot({ path: testInfo.outputPath('phone-3-approve.png') });
    await decide(submitStep.dialog, tKey('computer.choice.action.approve.label'), t('Cho phép bước này'));
    await panel.getByRole('button', { name: t('Đóng') }).tap();
    await expect(answer(page, 'Đã gửi form liên hệ trên cửa hàng mẫu (J8).')).toBeVisible({ timeout: 60_000 });
    const posts = await siteCalls(mark, 'POST', '/contact');
    expect(posts).toHaveLength(1);
    expect(posts[0].user).toBe(email);
  });
});
