import { spawn, spawnSync, type ChildProcess } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { expect, request, test, type Page } from '@playwright/test';
import { signIn } from './support/ux';
import { apiAs, composer, newConversation } from './support/workspace';

/**
 * Máy tính của chính người dùng (Spec 173, ADR 033; PC-11). Người dùng tải `cai-helper.pyz` từ Cài đặt, ghép bằng mã một
 * lần rồi để helper chạy (ở đây: process con của test, thư mục helper tạm như máy của người dùng). Chip ở ô nhập chọn
 * máy cho hội thoại trước tin nhắn đầu tiên; agent (model scripted, `PC11-MAY` trong `model-scripts/computer.json`) mở
 * site fixture `shop.localhost:8779` trên trình duyệt của helper, qua relay của API. Site chưa mở trên máy lần nào thì
 * chờ người cho phép; "luôn cho phép" ghi vào máy; ngắt máy thì helper xoá token và hồ sơ trình duyệt.
 */
const OWNER = 'user-computer-owner';
const AGENT = 'web-agent';
const SITE_CONTROL = `http://127.0.0.1:${process.env.CAI_E2E_COMPUTER_SITE_PORT ?? '8779'}`;
const DEVICE = 'Laptop E2E';

test.describe.configure({ mode: 'serial' });

let home = '';
let helper: ChildProcess | null = null;
let helperLog = '';

test.afterAll(async () => {
  if (helper && helper.exitCode === null) helper.kill('SIGTERM');
  // Máy nào còn lại của người mẫu (test dừng giữa chừng) thì ngắt, để lần chạy sau bắt đầu sạch.
  const api = await apiAs(OWNER);
  const body = await (await api.get('computer/devices')).json() as { items: { device_id: string }[] };
  for (const item of body.items) await api.delete(`computer/devices/${item.device_id}`);
  await api.dispose();
  if (home) rmSync(home, { recursive: true, force: true });
});

async function siteGets(since: number, path: string): Promise<number> {
  const api = await request.newContext();
  const items = await (await api.get(`${SITE_CONTROL}/_requests`)).json() as { method: string; path: string }[];
  await api.dispose();
  return items.slice(since).filter((item) => item.method === 'GET' && item.path === path).length;
}

async function siteMark(): Promise<number> {
  const api = await request.newContext();
  const items = await (await api.get(`${SITE_CONTROL}/_requests`)).json() as unknown[];
  await api.dispose();
  return items.length;
}

function python(args: string[]) {
  return spawnSync('python3', ['-I', ...args], { env: { ...process.env, CAI_HELPER_HOME: home }, encoding: 'utf8',
    timeout: 60_000 });
}

async function helperExit(): Promise<number | null> {
  if (!helper) return null;
  if (helper.exitCode !== null) return helper.exitCode;
  return new Promise((resolve) => helper!.once('exit', (code) => resolve(code)));
}

function step(page: Page) {
  const dialog = page.getByRole('dialog', { name: 'Yêu cầu duyệt' });
  return { dialog, card: dialog.getByTestId('computer-step') };
}

test('máy của bạn: tải và ghép cai-helper, chọn máy trước tin đầu tiên, cho phép site trên máy, ngắt máy', {
  tag: ['@ns:PC-11'],
}, async ({ page }, testInfo) => {
  test.skip(process.platform !== 'linux', 'Phiên trình duyệt (sessiond) của test chạy trên Linux');
  test.setTimeout(300_000);
  home = mkdtempSync(join(tmpdir(), 'cai-helper-e2e-'));
  await signIn(page, OWNER);

  // Cài đặt › Máy tính của agent › Máy tính của bạn: chưa có máy; "Kết nối máy tính" cho mã một lần và hai lệnh.
  await page.goto('/settings/computer');
  const section = page.getByRole('region', { name: 'Máy tính của bạn' });
  await expect(section).toContainText('Chưa kết nối máy nào. Agent dùng máy tính cloud.');
  await section.getByTestId('computer-device-connect').click();
  const pairing = page.getByTestId('computer-device-pairing');
  await expect(pairing).toContainText(`python cai-helper.pyz pair --server ${new URL(page.url()).origin} --code`);
  const [download] = await Promise.all([page.waitForEvent('download'),
    pairing.getByTestId('computer-helper-download').click()]);
  expect(download.suggestedFilename()).toBe('cai-helper.pyz');
  const archive = join(home, 'cai-helper.pyz');
  await download.saveAs(archive);
  const code = /Mã (\S+) dùng/.exec(await page.getByTestId('computer-pairing-code').innerText())?.[1] ?? '';
  expect(code).toMatch(/^[0-9A-Z]{4}-[0-9A-Z]{4}$/);
  await page.screenshot({ path: testInfo.outputPath('pc11-1-pairing.png') });

  // Trên "máy người dùng": pair (qua đúng địa chỉ trang hiện, như lệnh trong hộp thoại) rồi run.
  const paired = python([archive, 'pair', '--server', new URL(page.url()).origin, '--code', code, '--name', DEVICE]);
  expect(paired.status, paired.stdout + paired.stderr).toBe(0);
  helper = spawn('python3', ['-I', archive, 'run'], { env: { ...process.env, CAI_HELPER_HOME: home } });
  helper.stdout?.on('data', (chunk) => { helperLog += String(chunk); });
  helper.stderr?.on('data', (chunk) => { helperLog += String(chunk); });
  await expect(pairing).toBeHidden({ timeout: 20_000 });
  const row = section.getByTestId('computer-device');
  await expect(row).toContainText(DEVICE);
  await expect(row).toHaveAttribute('data-online', 'true', { timeout: 30_000 });
  await page.screenshot({ path: testInfo.outputPath('pc11-2-connected.png') });

  // Hội thoại mới: chip cạnh ô nhập chọn máy của bạn trước tin nhắn đầu tiên.
  const mark = await siteMark();
  await newConversation(page, AGENT);
  const chip = page.getByTestId('computer-device-chip');
  await expect(chip).toHaveText('Máy cloud');
  await chip.click();
  await page.getByRole('menu', { name: 'Máy tính cho hội thoại này' }).getByRole('menuitemradio', { name: new RegExp(DEVICE) })
    .click();
  await expect(chip).toContainText(DEVICE);
  await page.screenshot({ path: testInfo.outputPath('pc11-3-chip.png') });
  await composer(page).fill('Mở cửa hàng mẫu trên máy của tôi (PC11-MAY).');
  await composer(page).press('Enter');
  await expect(page).toHaveURL(/\/conversations\/(?!new)[^/]+$/);

  // Site chưa mở trên máy lần nào: chờ người cho phép; chưa cho phép thì site chưa nhận request nào.
  await page.getByRole('button', { name: 'Xem & duyệt', exact: true }).click({ timeout: 60_000 });
  const { dialog, card } = step(page);
  await expect(card).toHaveAttribute('data-kind', 'action', { timeout: 30_000 });
  await expect(card.getByTestId('computer-step-reason')).toHaveText('Agent chưa mở site này trên máy tính của bạn lần nào.');
  await expect(card.getByTestId('computer-step-device')).toHaveText(DEVICE);
  await expect(card.getByTestId('computer-step-site')).toHaveText('shop.localhost');
  expect(await siteGets(mark, '/')).toBe(0);
  await card.getByTestId('computer-step-always-allow').check();
  await page.screenshot({ path: testInfo.outputPath('pc11-4-approve-site.png') });
  await dialog.getByRole('radio', { name: /^Cho phép/ }).check();
  await dialog.getByRole('button', { name: 'Cho phép bước này', exact: true }).click();
  await expect(dialog.getByRole('radio')).toHaveCount(0);
  await dialog.getByRole('button', { name: 'Đóng' }).first().click();

  await expect(page.getByRole('article', { name: /^Tin nhắn từ / })
    .filter({ hasText: 'Đã mở cửa hàng mẫu trên máy tính của bạn (PC11).' })).toBeVisible({ timeout: 60_000 });
  expect(await siteGets(mark, '/')).toBeGreaterThan(0); // trình duyệt của helper đã mở site

  // Khung Máy tính: phiên chạy trên máy của bạn, màn hình trực tiếp qua relay.
  await page.getByTestId('live-computer').click();
  const panel = page.getByTestId('computer-panel');
  await expect(panel.getByTestId('computer-on-device')).toHaveText(`Trình duyệt chạy trên ${DEVICE}`);
  const live = panel.getByTestId('computer-live');
  await expect(live).toHaveAttribute('data-status', 'live', { timeout: 30_000 });
  await expect.poll(() => live.getByTestId('computer-screen').evaluate((canvas: HTMLCanvasElement) => canvas.width),
    { timeout: 20_000 }).toBeGreaterThan(300);
  await page.screenshot({ path: testInfo.outputPath('pc11-5-live-on-device.png') });

  // Site luôn cho phép nằm ở máy trong Cài đặt; ngắt máy → helper dừng, xoá token và hồ sơ.
  await page.goto('/settings/computer');
  await row.getByRole('button', { name: /^Site/ }).click();
  await expect(row.getByTestId('computer-device-sites')).toContainText('shop.localhost');
  await page.screenshot({ path: testInfo.outputPath('pc11-6-device-sites.png') });
  await row.getByRole('button', { name: `Ngắt ${DEVICE}` }).click();
  await page.getByTestId('computer-device-revoke-confirm').click();
  await expect(section).toContainText('Chưa kết nối máy nào.');
  // Phiên đang chạy trên máy đã ngắt kết thúc ngay.
  await expect(page.getByRole('region', { name: 'Máy tính đang chạy' })).toContainText('Không có máy tính nào đang chạy.');
  expect(await helperExit(), helperLog).toBe(3);
  expect(existsSync(join(home, 'config.json'))).toBe(false);
  expect(existsSync(join(home, 'profiles'))).toBe(false);
  await page.screenshot({ path: testInfo.outputPath('pc11-7-disconnected.png') });
});
