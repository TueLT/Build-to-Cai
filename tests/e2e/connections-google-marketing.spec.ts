import { randomUUID } from 'node:crypto';
import type { Page } from '@playwright/test';
import { expect, inLanguage, money, t, test, tKey, tPattern } from './support/journey';
import { apiAs, approveFromConversation, loginAs, openConnections, startConversation, toasts } from './support/workspace';

/**
 * Spec 134 (north star AP-2, AP-3, AP-11; hành trình J2; luật B3) trên server Google marketing chế độ fake (Google giả,
 * OAuth giả, không gọi Google), org `_sample_b`:
 * 1. Admin kết nối "Google Ads" bằng lan@hoamai.example: mục chỉ liệt kê tool `google_ads_*`, tool ghi "luôn chờ người
 *    duyệt"; tài sản là tài khoản Google Ads kèm tiền tệ. Kết nối "YouTube" riêng (đăng nhập riêng) và xem kênh.
 * 2. Agent đề xuất tạo chiến dịch tìm kiếm → thẻ duyệt nêu khoản chi theo VND của tài khoản quảng cáo, chiến dịch tạm
 *    dừng → duyệt → chiến dịch tạo ở trạng thái tạm dừng.
 * 3. Agent đề xuất tải video → thẻ duyệt nêu ai xem được (riêng tư), link video, khai báo trẻ em và nội dung AI → duyệt →
 *    video được tải lên.
 * 4. Spec 135: admin đặt trần chi tiêu tháng cho tài khoản quảng cáo ngay trên dòng tài sản → agent đề xuất chiến dịch vượt
 *    trần → thẻ duyệt hiện trần và câu "vượt trần" → duyệt → server từ chối, không tạo chiến dịch nào.
 * Model scripted: tests/e2e/model-scripts/connector-google-marketing.json (xếp trước luật kb-researcher của sample-b.json).
 * Tên connector, tài khoản, tài sản và câu xem trước của server Google marketing là dữ liệu (chỉ tiếng Việt): không dịch.
 */
const ADMIN = 'user-b-admin';
const REQUESTER = 'user-b-desk-head';
const RESEARCHER = 'Tra cứu sổ tay dịch vụ';
const ADS = 'Google Ads';
const YOUTUBE = 'YouTube';
const OWNER = 'lan@hoamai.example';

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

/** Audit `tool_call` gần đây của một tool, dạng `quyết định/kết quả`. */
async function toolCalls(tool: string): Promise<string[]> {
  const admin = await apiAs(ADMIN);
  const connectors = await (await admin.get('admin/connectors')).json();
  return (connectors.recent_calls as { tool_id: string; decision: string; result: string }[])
    .filter((call) => call.tool_id === tool).map((call) => `${call.decision}/${call.result}`);
}

/** Audit `tool_call` của một tool: bản xem trước cho thẻ duyệt (`preview_ok`) và đúng một lần ghi (allow/ok). */
async function expectOneWrite(tool: string): Promise<void> {
  const calls = await toolCalls(tool);
  expect(calls.filter((call) => call === 'allow/ok')).toHaveLength(1);
  expect(calls.every((call) => call === 'allow/ok' || call === 'allow/preview_ok')).toBe(true);
}

/** Ảnh cả bản xem trước của thẻ duyệt: tạm mở cao cửa sổ để hộp thoại không phải cuộn. */
async function fullPreview(page: Page, tool: ReturnType<Page['getByRole']>, name: string): Promise<void> {
  const size = page.viewportSize();
  await page.setViewportSize({ width: size?.width ?? 1280, height: 2600 });
  await tool.screenshot({ path: test.info().outputPath(name) });
  if (size) await page.setViewportSize(size);
}

/** Mở chi tiết một mục ở tab Khám phá, kết nối bằng `identity`; trả hộp chọn tool. */
async function connect(page: Page, name: string, identity: string) {
  await page.getByRole('tab', { name: t('Khám phá') }).click();
  const details = page.getByRole('dialog', { name, exact: true });
  await page.getByRole('region', { name, exact: true })
    .getByRole('button', { name: t('Xem chi tiết {{name}}', { name }), exact: true }).click();
  await expect(details).toContainText(t('Chưa kết nối tài khoản'));
  await details.getByRole('button', { name: tKey('connections.connect'), exact: true }).click();
  await signIn(page, identity);
  const picker = page.getByRole('dialog');
  await expect(picker).toContainText(t('Đã kết nối với {{email}}', { email: identity }));
  return picker;
}

/** Mở chi tiết một mục ở tab Của org và danh sách tài sản của tài khoản `identity`. */
async function assetsOf(page: Page, name: string, identity: string, count: number) {
  await page.getByRole('tab', { name: t('Của org') }).click();
  await page.getByRole('region', { name, exact: true })
    .getByRole('button', { name: t('Xem chi tiết {{name}}', { name }), exact: true }).click();
  const details = page.getByRole('dialog', { name, exact: true });
  const account = details.getByRole('list', { name: t('Tài khoản đã kết nối của {{name}}', { name }) })
    .getByRole('listitem', { name: identity, exact: true });
  await expect(account).toContainText(t('Đã kết nối'));
  await account.getByRole('button', { name: t('Xem {{count}} tài sản', { count }) }).click();
  const assets = account.getByRole('list', { name: t('Tài sản của {{label}}', { label: identity }) });
  await expect(assets.getByRole('listitem')).toHaveCount(count);
  return { details, assets };
}

test.describe.serial('connector Google marketing', () => {
  test('admin kết nối Google Ads và YouTube, xem tài khoản quảng cáo và kênh', {
    tag: ['@goal:J2', '@ns:AP-2', '@ns:AP-3', '@ns:AP-11'],
  }, async ({ page }) => {
    await loginAs(page, ADMIN);
    await openConnections(page);
    const picker = await connect(page, ADS, OWNER);
    // Chỉ họ tool Google Ads (tool GA4/YouTube cùng server không lọt vào); tool đọc chọn sẵn, tool ghi không chọn sẵn và
    // luôn chờ người duyệt (human_approval của mục).
    for (const tool of ['google_ads_list_customers', 'google_ads_campaigns', 'google_ads_report', 'google_ads_query',
      'google_ads_list_accounts']) {
      await expect(picker.getByRole('checkbox', { name: tool, exact: true })).toBeChecked();
    }
    for (const tool of ['google_ads_create_search_campaign', 'google_ads_set_status', 'google_ads_update_budget']) {
      const box = picker.getByRole('checkbox', { name: tool, exact: true });
      await expect(box).toBeEnabled();
      await expect(box).not.toBeChecked();
    }
    await expect(picker.getByRole('checkbox', { name: 'google_analytics_report', exact: true })).toHaveCount(0);
    await expect(picker.getByRole('checkbox', { name: 'youtube_upload_video', exact: true })).toHaveCount(0);
    await expect(picker.getByText(t('luôn chờ người duyệt')).first()).toBeVisible();
    await expect(picker.getByText(t('bộ duyệt tự động'))).toHaveCount(0);
    await picker.getByRole('checkbox', { name: 'google_ads_create_search_campaign', exact: true }).check();
    await page.screenshot({ path: test.info().outputPath('01-google-ads-tools.png'), fullPage: true });
    await picker.getByRole('button', { name: t('Xác nhận kết nối') }).click();
    await expect(toasts(page).getByText(tPattern('Đã lưu Template version {{version}}.'))).toBeVisible();

    // Tài sản: tài khoản Google Ads của shop, tiền tệ VND, đang hoạt động.
    const ads = await assetsOf(page, ADS, OWNER, 1);
    await expect(ads.assets).toContainText('Hoa Mai Ads');
    await expect(ads.assets).toContainText(t('Tài khoản Google Ads'));
    await expect(ads.assets).toContainText('VND');
    await expect(ads.assets).toContainText(tKey('connections.accounts.assets.status.active'));
    await page.screenshot({ path: test.info().outputPath('02-google-ads-account.png'), fullPage: true });
    await ads.details.getByRole('button', { name: t('Đóng') }).first().click();

    // YouTube: cùng người Google nhưng đăng nhập riêng (scope riêng của product); tài sản là kênh, link mở YouTube.
    const ytPicker = await connect(page, YOUTUBE, OWNER);
    await expect(ytPicker.getByRole('checkbox', { name: 'youtube_channel', exact: true })).toBeChecked();
    await expect(ytPicker.getByRole('checkbox', { name: 'google_ads_report', exact: true })).toHaveCount(0);
    await ytPicker.getByRole('checkbox', { name: 'youtube_upload_video', exact: true }).check();
    await ytPicker.getByRole('button', { name: t('Xác nhận kết nối') }).click();
    await expect(toasts(page).getByText(tPattern('Đã lưu Template version {{version}}.'))).toBeVisible();
    const channel = await assetsOf(page, YOUTUBE, OWNER, 1);
    await expect(channel.assets).toContainText(t('Kênh YouTube'));
    await expect(channel.assets.getByRole('link', { name: 'Hoa Mai Shop' })).toHaveAttribute('href',
      /^https:\/\/www\.youtube\.com\//);
    await page.screenshot({ path: test.info().outputPath('03-youtube-channel.png'), fullPage: true });
    // Hẹp như điện thoại, giao diện tối: danh sách tài sản không tràn ngang.
    await page.setViewportSize({ width: 390, height: 844 });
    await page.emulateMedia({ colorScheme: 'dark' });
    const box = await channel.assets.boundingBox();
    expect(box && box.x + box.width).toBeLessThanOrEqual(390);
    await page.screenshot({ path: test.info().outputPath('04-youtube-channel-phone-dark.png') });

    // API: mục YouTube không bật được tool Google Ads (một server, bốn mục).
    const admin = await apiAs(ADMIN);
    const preview = await (await admin.get('connectors/youtube/tools')).json();
    const mismatch = await admin.post('connectors/youtube/enable', {
      headers: { 'Idempotency-Key': randomUUID() }, data: { expected_template_version: preview.template_version,
        manifest_digest: preview.manifest_digest, tools: ['google_ads_report'] } });
    expect(mismatch.status()).toBe(422);
  });

  test('tạo chiến dịch Google Ads: thẻ duyệt nêu khoản chi theo VND, duyệt xong chiến dịch ở trạng thái tạm dừng', {
    tag: ['@goal:J2', '@ns:AP-11'],
  }, async ({ page }) => {
    await giveResearcher('google_ads_create_search_campaign');
    await loginAs(page, REQUESTER);
    await startConversation(page, 'Tạo chiến dịch Google Ads tìm kiếm cho hoa Tết (GADS-E2E-CAMPAIGN).', 'kb-researcher');

    const dialog = await approveFromConversation(page);
    await expect(dialog).toContainText('Tạo chiến dịch Google Ads Hoa Tết 2027 (tạm dừng)');
    const tool = dialog.getByRole('region', { name: t('Gọi tool ghi ra hệ thống ngoài') });
    await expect(tool).toContainText('google-ads');
    await expect(tool).toContainText('google_ads_create_search_campaign');
    await expect(tool.getByTestId('tool-preview-visibility')).toContainText('chiến dịch tạo ở trạng thái tạm dừng');
    await expect(tool.getByTestId('tool-preview-link')).toHaveAttribute('href', 'https://hoamai.vn/hoa-tet');
    const spend = tool.getByRole('group', { name: t('Khoản chi nếu duyệt') });
    await expect(spend).toContainText('1234567890');
    await expect(spend).toContainText(tPattern('{{amount}} mỗi ngày', { amount: money(300_000, 'VND') }));
    await expect(spend).toContainText(tPattern('Tối đa khoảng {{amount}} mỗi tháng', { amount: money(9_120_000, 'VND') }));
    await expect(spend).toContainText('Không chi tiền cho tới khi chiến dịch được bật');
    const changes = tool.getByRole('table', { name: t('Xem trước thay đổi') });
    await expect(changes.getByRole('row', { name: /^trạng thái/ })).toContainText('PAUSED (tạm dừng)');
    await expect(changes.getByRole('row', { name: /^ngân sách ngày/ })).toContainText('300.000 VND');
    await expect(changes.getByRole('row', { name: /^tiêu đề 1/ })).toContainText('Hoa Tết giao trong ngày');
    await expect(tool).toContainText('30,4 lần ngân sách ngày');
    await expect(tool.getByTestId('tool-preview-blocked')).toHaveCount(0);
    await page.screenshot({ path: test.info().outputPath('05-campaign-approval.png'), fullPage: true });
    await fullPreview(page, tool, '05b-campaign-preview.png');

    await dialog.getByRole('radio', { name: new RegExp(`^${tKey('approval.choice.approve.label')}`) }).check();
    await dialog.getByRole('button', { name: t('Duyệt và cho chạy') }).click();
    await expect(dialog.getByText(t('Tool đã chạy xong'), { exact: true })).toBeVisible({ timeout: 30_000 });
    await dialog.getByRole('button', { name: t('Đóng') }).first().click();
    await expect(page.getByRole('article', { name: t('Tin nhắn từ {{name}}', { name: RESEARCHER }) })
      .filter({ hasText: 'Đã tạo chiến dịch Google Ads Hoa Tết 2027 ở trạng thái tạm dừng' })).toBeVisible();
    await expectOneWrite('google_ads_create_search_campaign');
  });

  test('tải video YouTube: thẻ duyệt nêu ai xem được, khai báo trẻ em và nội dung AI, duyệt xong video được tải lên', {
    tag: ['@goal:J2', '@ns:AP-2'],
  }, async ({ page }) => {
    await giveResearcher('youtube_upload_video');
    await loginAs(page, REQUESTER);
    await startConversation(page, 'Tải video cắm hoa Tết lên kênh YouTube của shop (YT-E2E-UPLOAD).', 'kb-researcher');

    const dialog = await approveFromConversation(page);
    await expect(dialog).toContainText('Tải video cắm hoa Tết lên YouTube (riêng tư)');
    const tool = dialog.getByRole('region', { name: t('Gọi tool ghi ra hệ thống ngoài') });
    await expect(tool).toContainText('youtube_upload_video');
    await expect(tool.getByTestId('tool-preview-visibility')).toContainText('Riêng tư: chỉ chủ kênh và người được mời');
    await expect(tool.getByTestId('tool-preview-link')).toHaveAttribute('href',
      'https://cdn.hoamai.example/video/cam-hoa-tet.mp4');
    const changes = tool.getByRole('table', { name: t('Xem trước thay đổi') });
    await expect(changes.getByRole('row', { name: /^kênh/ })).toContainText('Hoa Mai Shop');
    await expect(changes.getByRole('row', { name: /^dành cho trẻ em/ })).toContainText('không');
    await expect(changes.getByRole('row', { name: /^nội dung tổng hợp\/AI/ })).toContainText('không');
    await expect(tool).toContainText('khoảng 100 video mỗi ngày');
    await page.screenshot({ path: test.info().outputPath('06-upload-approval.png'), fullPage: true });
    await fullPreview(page, tool, '06b-upload-preview.png');

    await dialog.getByRole('radio', { name: new RegExp(`^${tKey('approval.choice.approve.label')}`) }).check();
    await dialog.getByRole('button', { name: t('Duyệt và cho chạy') }).click();
    await expect(dialog.getByText(t('Tool đã chạy xong'), { exact: true })).toBeVisible({ timeout: 30_000 });
    await page.screenshot({ path: test.info().outputPath('07-upload-approved.png'), fullPage: true });
    await dialog.getByRole('button', { name: t('Đóng') }).first().click();
    await expect(page.getByRole('article', { name: t('Tin nhắn từ {{name}}', { name: RESEARCHER }) })
      .filter({ hasText: 'Đã tải video cắm hoa Tết lên YouTube Hoa Mai Shop' })).toBeVisible();
    await expectOneWrite('youtube_upload_video');
  });

  test('trần chi tiêu: admin đặt trần tháng cho tài khoản quảng cáo ngay trên dòng tài sản', {
    tag: ['@goal:J2', '@ns:AP-11'],
  }, async ({ page }) => {
    await loginAs(page, ADMIN);
    await openConnections(page);
    let ads = await assetsOf(page, ADS, OWNER, 1);
    const row = ads.assets.getByRole('listitem').first();
    const cap = money(5_000_000, 'VND');
    const capLabel = t('Trần chi tiêu một tháng ({{currency}})', { currency: 'VND' });
    await expect(row.getByTestId('spend-cap')).toHaveText(tKey('connections.accounts.spendCap.none'));
    await row.getByRole('button', { name: t('Đặt trần chi tiêu cho {{name}}', { name: 'Hoa Mai Ads' }) }).click();
    // Ô nhận số kiểu Việt hay Anh (dấu nhóm nghìn là chấm hoặc phẩy).
    await row.getByLabel(capLabel).fill('5.000.000');
    await expect(row).toContainText(tPattern('= {{amount}} một tháng', { amount: cap }));
    await expect(row).toContainText(tKey('connections.accounts.spendCap.hint'));
    await page.screenshot({ path: test.info().outputPath('08-spend-cap-editor.png'), fullPage: true });
    await row.getByRole('button', { name: t('Lưu trần') }).click();
    await expect(toasts(page).getByText(tPattern('Đã lưu trần chi tiêu: {{amount}} một tháng', { amount: cap })))
      .toBeVisible();
    // Tải lại trang: trần nằm ở connector server, danh sách tài sản đọc lại từ đó.
    await page.reload();
    ads = await assetsOf(page, ADS, OWNER, 1);
    await expect(ads.assets.getByTestId('spend-cap')).toHaveText(
      tPattern('Trần chi tiêu: {{amount}} một tháng', { amount: cap }));
    await page.screenshot({ path: test.info().outputPath('09-spend-cap-saved.png'), fullPage: true });
    // Hẹp như điện thoại, giao diện tối: ô sửa trần và các nút xuống dòng, không tràn ngang.
    await page.setViewportSize({ width: 390, height: 844 });
    await page.emulateMedia({ colorScheme: 'dark' });
    await ads.assets.getByRole('button', { name: t('Đổi trần chi tiêu của {{name}}', { name: 'Hoa Mai Ads' }) }).click();
    const editor = ads.assets.getByRole('listitem').first();
    // Trần hiện tại điền theo cách nhóm nghìn của ngôn ngữ giao diện.
    await expect(editor.getByLabel(capLabel)).toHaveValue(inLanguage({ vi: '5.000.000', en: '5,000,000' }));
    const box = await editor.boundingBox();
    expect(box && box.x + box.width).toBeLessThanOrEqual(390);
    await page.screenshot({ path: test.info().outputPath('09b-spend-cap-phone-dark.png') });
    await editor.getByRole('button', { name: tKey('connections.accounts.spendCap.cancel') }).click();
  });

  test('chiến dịch vượt trần chi tiêu: thẻ duyệt hiện trần, duyệt xong server từ chối và không tạo chiến dịch', {
    tag: ['@goal:J2', '@ns:AP-11'],
  }, async ({ page }) => {
    await giveResearcher('google_ads_create_search_campaign');
    await loginAs(page, REQUESTER);
    await startConversation(page, 'Tạo thêm chiến dịch Google Ads 300.000 ₫/ngày cho hoa Tết (GADS-E2E-CAP).', 'kb-researcher');
    const dialog = await approveFromConversation(page);
    const cap = money(5_000_000, 'VND');
    const tool = dialog.getByRole('region', { name: t('Gọi tool ghi ra hệ thống ngoài') });
    const spend = tool.getByRole('group', { name: t('Khoản chi nếu duyệt') });
    await expect(spend).toContainText(tPattern('Tối đa khoảng {{amount}} mỗi tháng', { amount: money(9_120_000, 'VND') }));
    await expect(spend).toContainText(tPattern('Trần chi tiêu admin đặt: {{amount}} một tháng', { amount: cap }));
    await expect(tool.getByTestId('tool-preview-blocked')).toContainText(
      tPattern('Vượt trần chi tiêu admin đặt ({{amount}} một tháng): duyệt sẽ không chạy được. Giảm ngân sách, hoặc nhờ '
        + 'admin nâng trần ở Kết nối.', { amount: cap }));
    await page.screenshot({ path: test.info().outputPath('10-over-cap-approval.png'), fullPage: true });
    await fullPreview(page, tool, '10b-over-cap-preview.png');

    // Người duyệt vẫn duyệt: connector server từ chối trước khi gọi Google, không có chiến dịch mới.
    await dialog.getByRole('radio', { name: new RegExp(`^${tKey('approval.choice.approve.label')}`) }).check();
    await dialog.getByRole('button', { name: t('Duyệt và cho chạy') }).click();
    await expect(dialog.getByText(t('Gọi tool thất bại'), { exact: true })).toBeVisible({ timeout: 30_000 });
    await expect(dialog.getByRole('alert').filter({ hasText: tKey('approval.toolEffect.spendCapRefused') })).toBeVisible();
    await page.screenshot({ path: test.info().outputPath('11-over-cap-refused.png'), fullPage: true });
    await dialog.getByRole('button', { name: t('Đóng') }).first().click();
    await expect(page.getByRole('article', { name: t('Tin nhắn từ {{name}}', { name: RESEARCHER }) })
      .filter({ hasText: 'Không tạo được chiến dịch: khoản chi vượt trần chi tiêu' })).toBeVisible();
    // Vẫn chỉ một lần ghi thành công (chiến dịch của bài trước); lần gọi vượt trần có trong audit với kết quả lỗi.
    const calls = await toolCalls('google_ads_create_search_campaign');
    expect(calls.filter((call) => call === 'allow/ok')).toHaveLength(1);
    expect(calls.filter((call) => call !== 'allow/ok' && call !== 'allow/preview_ok')).toHaveLength(1);
  });
});
