import { createDecipheriv, createECDH, createHmac, randomBytes, type ECDH } from 'node:crypto';
import { createServer, type IncomingHttpHeaders, type Server } from 'node:http';
import type { AddressInfo } from 'node:net';
import { expect, test, type APIRequestContext, type Request } from '@playwright/test';
import { signIn } from './support/ux';
import { apiAs } from './support/workspace';

/**
 * Spec 168 (AC-5, AC-6): thông báo ngoài app.
 * - Agent trả lời khi bạn đang xem hội thoại: không có push (thông báo tự đóng khi đã xem).
 * - Rời cAI rồi agent hỏi bạn: push tới thiết bị (mã hóa aes128gcm, VAPID), bấm link trong push mở đúng câu hỏi và đánh
 *   dấu đọc. Link trong email là cùng đường dẫn `/notifications/<id>`; email đi qua outbox (test DB).
 * - Tắt thông báo ngoài app của agent trong hồ sơ: không push nữa; Cài đặt › Thông báo có thiết bị và agent đã tắt.
 *
 * "Thiết bị" là dịch vụ push giả trên loopback (start-backend.mjs cho phép host 127.0.0.1 và đặt khóa VAPID của lần chạy):
 * Chromium headless không đăng ký được với dịch vụ push thật, nên thiết bị đăng ký qua API bằng khóa test tạo ở đây.
 * Model scripted: `tests/e2e/model-scripts/notifications-push.json`.
 */
const USER = 'user-sample-manager';
const AGENT_ID = 'sample-orchestrator';
const AGENT = 'Điều phối rà soát kho';
const SHOTS = 'test-results/notifications-push';
const QUESTION = 'PUSH-E2E-ASK: kiểm kho nào trước, kho-a hay kho-b? (dữ liệu tổng hợp)';

type PushRequest = { path: string; headers: IncomingHttpHeaders; body: Buffer };

/** Dịch vụ push giả: nhận mọi POST, trả 201. */
async function startPushService(): Promise<{ origin: string; received: PushRequest[]; server: Server }> {
  const received: PushRequest[] = [];
  const server = createServer((request, response) => {
    const chunks: Buffer[] = [];
    request.on('data', (chunk: Buffer) => chunks.push(chunk));
    request.on('end', () => {
      received.push({ path: request.url ?? '', headers: request.headers, body: Buffer.concat(chunks) });
      response.writeHead(201).end();
    });
  });
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
  return { origin: `http://127.0.0.1:${(server.address() as AddressInfo).port}`, received, server };
}

function hkdf(salt: Buffer, ikm: Buffer, info: Buffer, length: number): Buffer {
  const prk = createHmac('sha256', salt).update(ikm).digest();
  return createHmac('sha256', prk).update(Buffer.concat([info, Buffer.from([1])])).digest().subarray(0, length);
}

/** Giải mã body `aes128gcm` (RFC 8291 + RFC 8188, một record) bằng khóa của thiết bị. */
function decrypt(body: Buffer, device: ECDH, auth: Buffer): { title: string; body: string; url: string; tag: string } {
  const salt = body.subarray(0, 16);
  const idLength = body[20];
  const serverKey = body.subarray(21, 21 + idLength);
  const sealed = body.subarray(21 + idLength);
  const ikm = hkdf(auth, device.computeSecret(serverKey),
    Buffer.concat([Buffer.from('WebPush: info\0'), device.getPublicKey(), serverKey]), 32);
  const decipher = createDecipheriv('aes-128-gcm', hkdf(salt, ikm, Buffer.from('Content-Encoding: aes128gcm\0'), 16),
    hkdf(salt, ikm, Buffer.from('Content-Encoding: nonce\0'), 12));
  decipher.setAuthTag(sealed.subarray(-16));
  const plain = Buffer.concat([decipher.update(sealed.subarray(0, -16)), decipher.final()]);
  let end = plain.length - 1;
  while (end > 0 && plain[end] === 0) end -= 1; // bỏ padding; plain[end] là dấu record cuối (0x02)
  return JSON.parse(plain.subarray(0, end).toString('utf8'));
}

const idem = () => ({ 'Idempotency-Key': crypto.randomUUID() });

async function createConversation(api: APIRequestContext): Promise<string> {
  const created = await api.post('conversations', { headers: idem(), data: { target_agent_id: AGENT_ID } });
  expect(created.status(), await created.text()).toBe(201);
  return (await created.json()).conversation_id as string;
}

async function postMessage(api: APIRequestContext, conversationId: string, text: string): Promise<void> {
  const posted = await api.post(`conversations/${conversationId}/messages`, {
    headers: idem(), data: { target_agent_id: AGENT_ID, text } });
  expect(posted.status(), await posted.text()).toBe(202);
}

async function send(api: APIRequestContext, text: string): Promise<string> {
  const conversationId = await createConversation(api);
  await postMessage(api, conversationId, text);
  return conversationId;
}

type Notice = { notification_id: string; kind: string; target_ref: string; read_at: string | null };

async function notices(api: APIRequestContext, conversationId: string, kind: string): Promise<Notice[]> {
  const page = await (await api.get('notifications')).json();
  return (page.items as Notice[]).filter((item) => item.kind === kind && item.target_ref === conversationId);
}

async function setBrowserChannel(api: APIRequestContext, on: boolean): Promise<void> {
  const current = await (await api.get('me/preferences')).json();
  const prefs = current.notification_preferences;
  const saved = await api.put('me/preferences', { headers: idem(), data: {
    expected_version: current.version,
    notification_preferences: { channels: { email: prefs.channels.email, browser: on }, categories: prefs.categories },
  } });
  expect(saved.status(), await saved.text()).toBe(200);
}

test('thông báo ngoài app: không báo điều đang xem; rời cAI thì câu hỏi của agent tới thiết bị và mở đúng chỗ; tắt agent thì thôi', {
  tag: ['@goal:H2', '@ns:AC-5', '@ns:AC-6'],
}, async ({ browser }) => {
  test.setTimeout(240_000);
  const stamp = Date.now();
  const push = await startPushService();
  const device = createECDH('prime256v1');
  device.generateKeys();
  const auth = randomBytes(16);
  const api = await apiAs(USER);
  let subscriptionId: string | null = null;
  try {
    await api.put('muted-agents', { headers: idem(), data: { agent_ids: [] } });
    await setBrowserChannel(api, true);
    const config = await (await api.get('push/config')).json();
    expect(config.enabled).toBe(true);
    const subscribed = await api.post('push/subscriptions', { headers: idem(), data: {
      endpoint: `${push.origin}/push/${stamp}`,
      keys: { p256dh: device.getPublicKey().toString('base64url'), auth: auth.toString('base64url') },
      label: 'Thiết bị E2E (dịch vụ push giả)',
    } });
    expect(subscribed.status(), await subscribed.text()).toBe(201);
    subscriptionId = (await subscribed.json()).subscription_id;

    // AC-6: đang mở hội thoại khi agent trả lời → thông báo tự đóng, không có push. Mở hội thoại và đợi lần báo hiện
    // diện cuối của tab là `active: true` và đã có trả lời rồi mới gửi tin: lúc đổi trang, tab cũ báo rời (pagehide); run
    // xong trước khi trang mới báo lại thì người dùng đang vắng mặt nên push đi ngay (Spec 168 §2).
    const context = await browser.newContext();
    const page = await context.newPage();
    await signIn(page, USER);
    const doneId = await createConversation(api);
    const reports: { request: Request; active: boolean; answered: boolean }[] = [];
    const onRequest = (request: Request) => {
      if (request.url().endsWith('/api/v1/presence') && request.method() === 'PUT') {
        reports.push({ request, active: request.postDataJSON()?.active === true, answered: false });
      }
    };
    const onFinished = (request: Request) => {
      const report = reports.find((item) => item.request === request);
      if (report) report.answered = true;
    };
    page.on('request', onRequest);
    page.on('requestfinished', onFinished);
    await page.goto(`/conversations/${doneId}`);
    await expect.poll(() => { const last = reports.at(-1); return Boolean(last?.active && last.answered); }).toBe(true);
    page.off('request', onRequest);
    page.off('requestfinished', onFinished);
    await postMessage(api, doneId, `PUSH-E2E-DONE ${stamp}: tồn kho kho-a`);
    await expect(page.getByText('PUSH-E2E-DONE: kho-a còn 12 thùng').first()).toBeVisible({ timeout: 60_000 });
    await expect.poll(async () => (await notices(api, doneId, 'request.finished')).map((item) => Boolean(item.read_at)),
      { timeout: 30_000 }).toEqual([true]);
    // Quá thời gian chờ push (20 giây ở E2E) và hơn hai vòng gửi thông báo (2 giây ở E2E): vẫn không có push nào.
    await page.waitForTimeout(26_000);
    expect(push.received).toHaveLength(0);

    // AC-5: rời cAI (đóng tab: báo hết hiện diện) rồi agent hỏi bạn → push ngay vòng gửi thông báo kế tiếp.
    await page.close();
    const askId = await send(api, `PUSH-E2E-ASK ${stamp}: kiểm tồn kho trước khi giao`);
    await expect.poll(() => push.received.length, { timeout: 60_000 }).toBe(1);
    const [delivered] = push.received;
    expect(delivered.path).toBe(`/push/${stamp}`);
    expect(delivered.headers['content-encoding']).toBe('aes128gcm');
    expect(delivered.headers.urgency).toBe('high');
    expect(Number(delivered.headers.ttl)).toBeGreaterThan(0);
    expect(delivered.headers.authorization).toMatch(new RegExp(`^vapid t=[\\w-]+\\.[\\w-]+\\.[\\w-]+, k=${config.public_key}$`));
    const payload = decrypt(delivered.body, device, auth);
    const [question] = await notices(api, askId, 'request.question');
    expect(payload).toEqual({ title: 'Agent đang hỏi bạn', body: `${AGENT} hỏi bạn: ${QUESTION}`,
      url: `/notifications/${encodeURIComponent(question.notification_id)}`, tag: question.notification_id });

    // Bấm thông báo = mở link: đánh dấu đọc rồi tới đúng câu hỏi trong hội thoại.
    const opened = await context.newPage();
    await signIn(opened, USER);
    await opened.goto(payload.url);
    await expect(opened).toHaveURL(new RegExp(`/conversations/${askId}$`));
    await expect(opened.getByText(QUESTION).first()).toBeVisible();
    expect((await notices(api, askId, 'request.question'))[0].read_at).not.toBeNull();
    await opened.screenshot({ path: `${SHOTS}/opened-from-push.png` });

    // Tắt thông báo ngoài app của agent ngay trong hồ sơ của nó.
    await opened.getByRole('button', { name: `Xem hồ sơ ${AGENT}` }).first().click();
    const toggle = opened.getByRole('switch', { name: 'Thông báo ngoài app' });
    await expect(toggle).toHaveAttribute('aria-checked', 'true');
    await toggle.click();
    await expect(toggle).toHaveAttribute('aria-checked', 'false');
    await expect.poll(async () => (await (await api.get('muted-agents')).json()).agent_ids).toEqual([AGENT_ID]);
    await opened.screenshot({ path: `${SHOTS}/agent-switch-off.png` });

    // Cài đặt › Thông báo: thiết bị nhận push và agent đã tắt.
    await opened.goto('/settings/notifications');
    const devices = opened.getByRole('list', { name: 'Danh sách thiết bị nhận thông báo' });
    await expect(devices.getByText('Thiết bị E2E (dịch vụ push giả)')).toBeVisible();
    await expect(devices.getByText(/Gửi lần cuối/)).toBeVisible();
    await expect(opened.getByRole('button', { name: `Bật lại thông báo của ${AGENT}` })).toBeVisible();
    await opened.screenshot({ path: `${SHOTS}/settings.png`, fullPage: true });
    await opened.setViewportSize({ width: 390, height: 844 });
    await opened.goto('/settings/notifications');
    await expect(devices.getByText('Thiết bị E2E (dịch vụ push giả)')).toBeVisible();
    expect(await opened.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await opened.screenshot({ path: `${SHOTS}/settings-phone.png`, fullPage: true });
    await opened.close();

    // Agent đã tắt: câu hỏi mới vẫn ở chuông, nhưng không có push.
    const mutedId = await send(api, `PUSH-E2E-ASK ${stamp}-2: kiểm lại`);
    await expect.poll(async () => (await notices(api, mutedId, 'request.question')).length, { timeout: 60_000 }).toBe(1);
    // Quá thời gian chờ push và hai vòng gửi (kể cả khi hiện diện của tab vừa đóng chưa kịp hết): vẫn chỉ một push.
    await new Promise((resolve) => { setTimeout(resolve, 25_000); });
    expect(push.received).toHaveLength(1);
    await context.close();
  } finally {
    await api.put('muted-agents', { headers: idem(), data: { agent_ids: [] } });
    if (subscriptionId) await api.delete(`push/subscriptions/${subscriptionId}`, { headers: idem() });
    await setBrowserChannel(api, false).catch(() => undefined);
    await api.dispose();
    push.server.close();
  }
});
