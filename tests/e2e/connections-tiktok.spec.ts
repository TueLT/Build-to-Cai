import { randomUUID } from 'node:crypto';
import type { Page } from '@playwright/test';
import { expect, money, t, test, tKey, tPattern } from './support/journey';
import { apiAs, approveFromConversation, loginAs, openConnections, startConversation, toasts } from './support/workspace';

/**
 * Spec 133 (north star AP-2, AP-3, AP-11; hành trình J2; luật B3) trên server TikTok chế độ fake (TikTok giả, OAuth giả,
 * không gọi TikTok), org `_sample_b`:
 * 1. Admin kết nối "TikTok" bằng tài khoản @hoamai.shop: mục chỉ liệt kê tool đăng bài và số liệu, tool ghi "luôn chờ
 *    người duyệt"; tài sản là tài khoản TikTok. Kết nối "Quảng cáo TikTok" riêng và xem nhà quảng cáo kèm tiền tệ.
 * 2. Agent đề xuất đăng video → thẻ duyệt nêu ai nhìn thấy (quyền riêng tư), link mở video, nhãn nội dung quảng bá, xác
 *    nhận nhạc của TikTok, tương tác tắt sẵn → duyệt → video được tải lên và đăng.
 * 3. Agent đề xuất tạo chiến dịch → thẻ duyệt nêu khoản chi theo VND của nhà quảng cáo → duyệt → chiến dịch tạo ở trạng
 *    thái tắt.
 * Model scripted: tests/e2e/model-scripts/connector-tiktok.json (xếp trước luật kb-researcher chung của sample-b.json).
 * Tên connector, tài khoản, nội dung bài và câu xem trước của server TikTok là dữ liệu (chỉ tiếng Việt): không dịch.
 */
const ADMIN = 'user-b-admin';
const REQUESTER = 'user-b-desk-head';
const RESEARCHER = 'Tra cứu sổ tay dịch vụ';
const CONTENT = 'TikTok';
const ADS = 'Quảng cáo TikTok';
const SHOP = '@hoamai.shop';
const OWNER = 'Trần Minh Anh';

/** Qua cảnh báo, chọn danh tính trên màn đồng ý giả của connector kit (trang của server, chỉ tiếng Việt) rồi chờ quay
 * về Cài đặt › Kết nối. */
async function signIn(page: Page, identity: string): Promise<void> {
  const warning = page.getByRole('dialog');
  await expect(warning.getByRole('note')).toContainText(t('Nên dùng một tài khoản riêng cho agent (ví dụ tài khoản Google hoặc trang dành riêng cho agent). Agent thấy toàn bộ những gì tài khoản này thấy, và mọi người dùng được agent có tool này đều thấy như vậy. Chỉ share cho tài khoản đó tài liệu dành cho agent.'));
  await warning.getByRole('button', { name: t('Tiếp tục đăng nhập') }).click();
  await page.getByRole('link', { name: `Cho phép bằng ${identity}`, exact: true }).click();
  await page.waitForURL(/127\.0\.0\.1:\d+\/settings\/connectors/);
  await expect(toasts(page).getByText(t('Đã kết nối tài khoản.'))).toBeVisible();
}

/** Gắn thêm một tool (đã bật cho org) vào kb-researcher qua API. Template không khai effect riêng (Spec 091). */
async function giveResearcher(tool: string): Promise<void> {
  const admin = await apiAs(ADMIN);
  const config = await (await admin.get('agents/kb-researcher/configuration')).json();
  if (config.tool_ids.includes(tool)) return;
  const revision = await admin.post('agents/kb-researcher/configuration-revisions', {
    headers: { 'Idempotency-Key': randomUUID() }, data: {
      name: config.name, description: config.description, role: config.role, instructions: config.instructions,
      model_ref: config.model_ref, skill_ids: config.skill_ids, delegate_agent_ids: config.delegate_agent_ids,
      expected_version: config.version, tool_ids: [...config.tool_ids, tool] } });
  expect(revision.ok(), await revision.text()).toBe(true);
}

/** Audit `tool_call` của một tool: bản xem trước cho thẻ duyệt (`preview_ok`) và đúng một lần ghi (allow/ok). */
async function expectOneWrite(tool: string): Promise<void> {
  const admin = await apiAs(ADMIN);
  const connectors = await (await admin.get('admin/connectors')).json();
  const calls = (connectors.recent_calls as { tool_id: string; decision: string; result: string }[])
    .filter((call) => call.tool_id === tool).map((call) => `${call.decision}/${call.result}`);
  expect(calls.filter((call) => call === 'allow/ok')).toHaveLength(1);
  expect(calls.every((call) => call === 'allow/ok' || call === 'allow/preview_ok')).toBe(true);
}

test.describe.serial('connector TikTok', () => {
  test('admin kết nối TikTok và quảng cáo TikTok, xem tài khoản và nhà quảng cáo', {
    tag: ['@goal:J2', '@ns:AP-2', '@ns:AP-3', '@ns:AP-11'],
  }, async ({ page }) => {
    await loginAs(page, ADMIN);
    await openConnections(page);
    await page.getByRole('tab', { name: t('Khám phá') }).click();
    const contentTile = page.getByRole('region', { name: CONTENT, exact: true });
    const details = page.getByRole('dialog', { name: CONTENT, exact: true });
    await contentTile.getByRole('button', { name: t('Xem chi tiết {{name}}', { name: CONTENT }), exact: true }).click();
    await expect(details).toContainText(t('Chưa kết nối tài khoản'));
    await details.getByRole('button', { name: tKey('connections.connect'), exact: true }).click();
    await signIn(page, SHOP);

    // Chọn tool: chỉ họ tool đăng bài/số liệu (tool quảng cáo cùng server không lọt vào), tool đọc chọn sẵn, tool ghi
    // không chọn sẵn và luôn chờ người duyệt (human_approval của mục).
    const picker = page.getByRole('dialog');
    await expect(picker).toContainText(t('Đã kết nối với {{email}}', { email: SHOP }));
    for (const tool of ['tiktok_profile', 'tiktok_videos_list', 'tiktok_creator_info', 'tiktok_post_status',
      'tiktok_content_list_accounts']) {
      await expect(picker.getByRole('checkbox', { name: tool, exact: true })).toBeChecked();
    }
    for (const tool of ['tiktok_publish_video', 'tiktok_publish_photos', 'tiktok_upload_draft']) {
      const box = picker.getByRole('checkbox', { name: tool, exact: true });
      await expect(box).toBeEnabled();
      await expect(box).not.toBeChecked();
    }
    await expect(picker.getByRole('checkbox', { name: 'tiktok_ads_create_campaign', exact: true })).toHaveCount(0);
    await expect(picker.getByText(t('luôn chờ người duyệt')).first()).toBeVisible();
    await expect(picker.getByText(t('bộ duyệt tự động'))).toHaveCount(0);
    await picker.getByRole('checkbox', { name: 'tiktok_publish_video', exact: true }).check();
    await page.screenshot({ path: test.info().outputPath('01-tiktok-tools.png'), fullPage: true });
    await picker.getByRole('button', { name: t('Xác nhận kết nối') }).click();
    await expect(toasts(page).getByText(tPattern('Đã lưu Template version {{version}}.'))).toBeVisible();

    // Chi tiết ở tab Của org: nhãn là @username, tài sản là tài khoản TikTok.
    await page.getByRole('tab', { name: t('Của org') }).click();
    await contentTile.getByRole('button', { name: t('Xem chi tiết {{name}}', { name: CONTENT }), exact: true }).click();
    const accounts = details.getByRole('list', { name: t('Tài khoản đã kết nối của {{name}}', { name: CONTENT }) });
    const shop = accounts.getByRole('listitem', { name: SHOP, exact: true });
    await expect(shop).toContainText(t('Đã kết nối'));
    await shop.getByRole('button', { name: t('Xem {{count}} tài sản', { count: 1 }) }).click();
    const assets = shop.getByRole('list', { name: t('Tài sản của {{label}}', { label: SHOP }) });
    await expect(assets.getByRole('listitem')).toHaveCount(1);
    await expect(assets).toContainText(t('Tài khoản TikTok'));
    await expect(assets).toContainText(SHOP);
    await page.screenshot({ path: test.info().outputPath('02-tiktok-account.png'), fullPage: true });
    await details.getByRole('button', { name: t('Đóng') }).first().click();

    // Quảng cáo TikTok: app TikTok for Business riêng, kết nối riêng; tài sản là nhà quảng cáo kèm tiền tệ.
    await page.getByRole('tab', { name: t('Khám phá') }).click();
    const adsTile = page.getByRole('region', { name: ADS, exact: true });
    const adsDetails = page.getByRole('dialog', { name: ADS, exact: true });
    await adsTile.getByRole('button', { name: t('Xem chi tiết {{name}}', { name: ADS }), exact: true }).click();
    await expect(adsDetails).toContainText(t('Chưa kết nối tài khoản'));
    await adsDetails.getByRole('button', { name: tKey('connections.connect'), exact: true }).click();
    await signIn(page, OWNER);
    const adsPicker = page.getByRole('dialog');
    await expect(adsPicker).toContainText(t('Đã kết nối với {{email}}', { email: OWNER }));
    await expect(adsPicker.getByRole('checkbox', { name: 'tiktok_ads_list_advertisers', exact: true })).toBeChecked();
    await expect(adsPicker.getByRole('checkbox', { name: 'tiktok_publish_video', exact: true })).toHaveCount(0);
    await adsPicker.getByRole('checkbox', { name: 'tiktok_ads_create_campaign', exact: true }).check();
    await adsPicker.getByRole('button', { name: t('Xác nhận kết nối') }).click();
    await expect(toasts(page).getByText(tPattern('Đã lưu Template version {{version}}.'))).toBeVisible();
    await page.getByRole('tab', { name: t('Của org') }).click();
    await adsTile.getByRole('button', { name: t('Xem chi tiết {{name}}', { name: ADS }), exact: true }).click();
    await adsDetails.getByRole('button', { name: t('Xem {{count}} tài sản', { count: 2 }) }).click();
    const advertisers = adsDetails.getByRole('list', { name: t('Tài sản của {{label}}', { label: OWNER }) });
    await expect(advertisers.getByRole('listitem')).toHaveCount(2);
    await expect(advertisers).toContainText(t('Nhà quảng cáo TikTok'));
    await expect(advertisers).toContainText('VND');
    await expect(advertisers).toContainText('USD');
    await expect(advertisers).toContainText(tKey('connections.accounts.assets.status.active'));
    await page.screenshot({ path: test.info().outputPath('03-tiktok-advertisers.png'), fullPage: true });
    // Hẹp như điện thoại, giao diện tối: danh sách nhà quảng cáo không tràn ngang.
    await page.setViewportSize({ width: 390, height: 844 });
    await page.emulateMedia({ colorScheme: 'dark' });
    const box = await advertisers.boundingBox();
    expect(box && box.x + box.width).toBeLessThanOrEqual(390);
    await page.screenshot({ path: test.info().outputPath('04-tiktok-advertisers-phone-dark.png') });

    // API: mục quảng cáo không bật được tool đăng bài (một server, hai mục).
    const admin = await apiAs(ADMIN);
    const preview = await (await admin.get('connectors/tiktok-ads/tools')).json();
    const mismatch = await admin.post('connectors/tiktok-ads/enable', { headers: { 'Idempotency-Key': randomUUID() },
      data: { expected_template_version: preview.template_version, manifest_digest: preview.manifest_digest,
        tools: ['tiktok_publish_video'] } });
    expect(mismatch.status()).toBe(422);
  });

  test('đăng video TikTok: thẻ duyệt nêu quyền riêng tư, nhãn quảng bá và link video, duyệt xong video được đăng', {
    tag: ['@goal:J2', '@ns:AP-2'],
  }, async ({ page }) => {
    await giveResearcher('tiktok_publish_video');
    await loginAs(page, REQUESTER);
    await startConversation(page, 'Đăng video bó hoa Tết lên TikTok của shop (TIKTOK-E2E-POST).', 'kb-researcher');

    const dialog = await approveFromConversation(page);
    await expect(dialog).toContainText('Đăng video Tết lên TikTok');
    const tool = dialog.getByRole('region', { name: t('Gọi tool ghi ra hệ thống ngoài') });
    await expect(tool).toContainText('tiktok-content');
    await expect(tool).toContainText('tiktok_publish_video');
    // Bản xem trước của server theo Content Sharing Guidelines: ai nhìn thấy, link video, nhãn quảng bá, xác nhận nhạc,
    // tương tác tắt sẵn.
    await expect(tool.getByTestId('tool-preview-visibility')).toContainText('Công khai: mọi người trên TikTok đều xem được');
    await expect(tool.getByTestId('tool-preview-link')).toHaveAttribute('href',
      'https://cdn.hoamai.example/video/bo-hoa-tet.mp4');
    await expect(tool).toContainText('TikTok gắn nhãn "Promotional content" cho bài.');
    await expect(tool).toContainText('Music Usage Confirmation');
    const changes = tool.getByRole('table', { name: t('Xem trước thay đổi') });
    await expect(changes.getByRole('row', { name: /^duet/ })).toContainText('tắt');
    await expect(changes.getByRole('row', { name: /^nội dung quảng bá/ })).toContainText('Promotional content');
    await expect(tool.getByTestId('tool-preview-blocked')).toHaveCount(0);
    await page.screenshot({ path: test.info().outputPath('05-post-approval.png'), fullPage: true });

    await dialog.getByRole('radio', { name: new RegExp(`^${tKey('approval.choice.approve.label')}`) }).check();
    await dialog.getByRole('button', { name: t('Duyệt và cho chạy') }).click();
    await expect(dialog.getByText(t('Tool đã chạy xong'), { exact: true })).toBeVisible({ timeout: 30_000 });
    await page.screenshot({ path: test.info().outputPath('06-post-approved.png'), fullPage: true });
    await dialog.getByRole('button', { name: t('Đóng') }).first().click();
    await expect(page.getByRole('article', { name: t('Tin nhắn từ {{name}}', { name: RESEARCHER }) })
      .filter({ hasText: 'Đã đăng video Tết lên TikTok @hoamai.shop' })).toBeVisible();
    await expectOneWrite('tiktok_publish_video');
  });

  test('tạo chiến dịch TikTok: thẻ duyệt nêu khoản chi theo VND, duyệt xong chiến dịch ở trạng thái tắt', {
    tag: ['@goal:J2', '@ns:AP-11'],
  }, async ({ page }) => {
    await giveResearcher('tiktok_ads_create_campaign');
    await loginAs(page, REQUESTER);
    await startConversation(page, 'Tạo chiến dịch quảng cáo Tết trên TikTok (TIKTOK-E2E-ADS).', 'kb-researcher');

    const dialog = await approveFromConversation(page);
    await expect(dialog).toContainText('Tạo chiến dịch TikTok Hoa Tết 2027 (tắt)');
    const tool = dialog.getByRole('region', { name: t('Gọi tool ghi ra hệ thống ngoài') });
    await expect(tool).toContainText('tiktok-ads');
    await expect(tool.getByTestId('tool-preview-visibility')).toContainText('chưa chạy và chưa chi tiền');
    const spend = tool.getByRole('group', { name: t('Khoản chi nếu duyệt') });
    await expect(spend).toContainText('7300000000000000001');
    await expect(spend).toContainText(tPattern('{{amount}} mỗi ngày', { amount: money(300_000, 'VND') }));
    await expect(spend).toContainText(tPattern('Tối đa khoảng {{amount}} mỗi tháng', { amount: money(9_120_000, 'VND') }));
    await expect(spend).toContainText('Không chi cho tới khi chiến dịch được bật');
    await page.screenshot({ path: test.info().outputPath('07-campaign-approval.png'), fullPage: true });

    await dialog.getByRole('radio', { name: new RegExp(`^${tKey('approval.choice.approve.label')}`) }).check();
    await dialog.getByRole('button', { name: t('Duyệt và cho chạy') }).click();
    await expect(dialog.getByText(t('Tool đã chạy xong'), { exact: true })).toBeVisible();
    await dialog.getByRole('button', { name: t('Đóng') }).first().click();
    await expect(page.getByRole('article', { name: t('Tin nhắn từ {{name}}', { name: RESEARCHER }) })
      .filter({ hasText: 'Đã tạo chiến dịch TikTok Hoa Tết 2027 ở trạng thái tắt' })).toBeVisible();
    await expectOneWrite('tiktok_ads_create_campaign');
  });
});
