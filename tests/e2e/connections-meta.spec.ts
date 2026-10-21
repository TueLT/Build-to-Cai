import { randomUUID } from 'node:crypto';
import { expect, test, type Page } from '@playwright/test';
import { apiAs, approveFromConversation, loginAs, openConnections, startConversation } from './support/workspace';

/**
 * Spec 132 (north star AP-2, AP-3, AP-11; hành trình J2; luật B3) trên server Meta chế độ fake (Graph giả, OAuth giả,
 * không gọi Meta), org `_sample_b`:
 * 1. Admin kết nối "Facebook Page và Instagram" bằng token hệ thống của doanh nghiệp, mục chỉ liệt kê tool của họ mình,
 *    tool ghi ghi rõ "luôn chờ người duyệt"; thêm tài khoản thứ hai (token người dùng), đổi mặc định, xem tài sản; kết
 *    nối "Quảng cáo Meta" và xem tài khoản quảng cáo kèm tiền tệ.
 * 2. Agent đề xuất tạo chiến dịch (Template không có effect riêng: effect suy ra từ tool, Spec 091) → thẻ duyệt nêu ai
 *    nhìn thấy và khoản chi theo tiền tệ của tài khoản → duyệt → chiến dịch tạo ở trạng thái tạm dừng.
 * Model scripted: tests/e2e/model-scripts/meta-ads.json.
 */
const ADMIN = 'user-b-admin';
const REQUESTER = 'user-b-desk-head';
const RESEARCHER = 'Tra cứu sổ tay dịch vụ';
const PAGES = 'Facebook Page và Instagram';
const ADS = 'Quảng cáo Meta';
/** Thông báo đẩy (toast) ở góc trên: vùng live "Thông báo trạng thái". */
const toasts = (page: Page) => page.getByRole('region', { name: 'Thông báo trạng thái' });

/** Từ tab Khám phá hoặc Của org: mở chi tiết connector, bấm Kết nối (hoặc Thêm tài khoản), qua cảnh báo, chọn danh
 * tính trên màn đồng ý giả của connector kit rồi chờ quay về Cài đặt › Kết nối. */
async function signIn(page: Page, identity: string): Promise<void> {
  const warning = page.getByRole('dialog');
  await expect(warning.getByRole('note')).toContainText('tài khoản riêng cho agent');
  await warning.getByRole('button', { name: 'Tiếp tục đăng nhập' }).click();
  await page.getByRole('link', { name: `Cho phép bằng ${identity}`, exact: true }).click();
  await page.waitForURL(/127\.0\.0\.1:\d+\/settings\/connectors/);
  await expect(toasts(page).getByText('Đã kết nối tài khoản.')).toBeVisible();
}

test.describe.serial('connector Meta', () => {
  test('admin kết nối Page và Instagram, thêm tài khoản, xem tài sản, kết nối quảng cáo', {
    tag: ['@goal:J2', '@ns:AP-2', '@ns:AP-3', '@ns:AP-11'],
  }, async ({ page }) => {
    await loginAs(page, ADMIN);
    await openConnections(page);
    await page.getByRole('tab', { name: 'Khám phá' }).click();
    const pagesTile = page.getByRole('region', { name: PAGES });
    const details = page.getByRole('dialog', { name: PAGES, exact: true });
    await pagesTile.getByRole('button', { name: `Xem chi tiết ${PAGES}` }).click();
    await expect(details).toContainText('Chưa kết nối tài khoản');
    await details.getByRole('button', { name: 'Kết nối', exact: true }).click();
    await signIn(page, 'Hoa Mai Shop');

    // Chọn tool: chỉ tool của họ Page/Instagram (tool quảng cáo cùng server không lọt vào mục này), tool đọc chọn sẵn,
    // tool ghi nằm trong nhóm "Cho phép thay đổi", không chọn sẵn, luôn chờ người duyệt (human_approval của mục).
    const picker = page.getByRole('dialog');
    await expect(picker).toContainText('Đã kết nối với Hoa Mai Shop');
    for (const tool of ['facebook_list_pages', 'facebook_list_posts', 'instagram_list_media', 'meta_pages_list_accounts']) {
      await expect(picker.getByRole('checkbox', { name: tool, exact: true })).toBeChecked();
    }
    for (const tool of ['facebook_publish_post', 'facebook_reply_comment', 'facebook_delete_post', 'instagram_publish']) {
      const box = picker.getByRole('checkbox', { name: tool, exact: true });
      await expect(box).toBeEnabled();
      await expect(box).not.toBeChecked();
    }
    await expect(picker.getByRole('checkbox', { name: 'meta_ads_create_campaign', exact: true })).toHaveCount(0);
    await expect(picker.getByText('luôn chờ người duyệt').first()).toBeVisible();
    await expect(picker.getByText('bộ duyệt tự động')).toHaveCount(0);
    await picker.getByRole('checkbox', { name: 'facebook_publish_post', exact: true }).check();
    await page.screenshot({ path: test.info().outputPath('01-pages-tools.png'), fullPage: true });
    await picker.getByRole('button', { name: 'Xác nhận kết nối' }).click();
    await expect(toasts(page).getByText('Đã lưu Template version')).toBeVisible();

    // Chi tiết ở tab Của org: tài khoản có nhãn là tên doanh nghiệp, mặc định, khỏe, không hết hạn; tài sản mở tại chỗ.
    await page.getByRole('tab', { name: 'Của org' }).click();
    await pagesTile.getByRole('button', { name: `Xem chi tiết ${PAGES}` }).click();
    const accounts = details.getByRole('list', { name: `Tài khoản đã kết nối của ${PAGES}` });
    const shop = accounts.getByRole('listitem', { name: 'Hoa Mai Shop', exact: true });
    // Một tài khoản: không có huy hiệu Mặc định (chỉ hiện khi có từ hai tài khoản).
    await expect(shop).toContainText('Đã kết nối');
    await expect(accounts.getByRole('listitem', { name: 'Trần Minh Anh', exact: true })).toHaveCount(0);
    await shop.getByRole('button', { name: 'Xem 2 tài sản' }).click();
    const assets = shop.getByRole('list', { name: 'Tài sản của Hoa Mai Shop' });
    await expect(assets.getByRole('listitem')).toHaveCount(2);
    await expect(assets).toContainText('Page Facebook');
    await expect(assets).toContainText('Instagram');
    await expect(assets).toContainText('hoamai.shop');
    await page.screenshot({ path: test.info().outputPath('02-pages-account-assets.png'), fullPage: true });

    // AP-3: thêm tài khoản thứ hai (token người dùng của chủ shop) rồi đặt làm mặc định.
    await details.getByRole('button', { name: 'Thêm tài khoản' }).click();
    await signIn(page, 'Trần Minh Anh');
    await page.getByRole('tab', { name: 'Của org' }).click();
    if (!(await details.isVisible())) await pagesTile.getByRole('button', { name: `Xem chi tiết ${PAGES}` }).click();
    const owner = accounts.getByRole('listitem', { name: 'Trần Minh Anh', exact: true });
    await expect(owner).toBeVisible();
    await expect(shop).toBeVisible();
    await details.getByRole('button', { name: 'Đặt Trần Minh Anh làm tài khoản mặc định' }).click();
    await expect(toasts(page).getByText('Đã đặt Trần Minh Anh làm tài khoản mặc định.')).toBeVisible();
    await expect(owner).toContainText('Mặc định');
    await expect(shop.getByRole('button', { name: 'Đặt Hoa Mai Shop làm tài khoản mặc định' })).toBeVisible();
    await page.screenshot({ path: test.info().outputPath('03-pages-two-accounts.png'), fullPage: true });
    await details.getByRole('button', { name: 'Đóng' }).first().click();

    // Quảng cáo Meta: kết nối riêng (tài khoản Page không kết nối quảng cáo); tài sản là tài khoản quảng cáo kèm tiền tệ.
    await page.getByRole('tab', { name: 'Khám phá' }).click();
    const adsTile = page.getByRole('region', { name: ADS });
    const adsDetails = page.getByRole('dialog', { name: ADS, exact: true });
    await adsTile.getByRole('button', { name: `Xem chi tiết ${ADS}` }).click();
    await expect(adsDetails).toContainText('Chưa kết nối tài khoản');
    await adsDetails.getByRole('button', { name: 'Kết nối', exact: true }).click();
    await signIn(page, 'Trần Minh Anh');
    const adsPicker = page.getByRole('dialog');
    await expect(adsPicker).toContainText('Đã kết nối với Trần Minh Anh');
    await expect(adsPicker.getByRole('checkbox', { name: 'meta_ads_list_ad_accounts', exact: true })).toBeChecked();
    await expect(adsPicker.getByRole('checkbox', { name: 'facebook_publish_post', exact: true })).toHaveCount(0);
    await adsPicker.getByRole('checkbox', { name: 'meta_ads_create_campaign', exact: true }).check();
    await adsPicker.getByRole('button', { name: 'Xác nhận kết nối' }).click();
    await expect(toasts(page).getByText('Đã lưu Template version')).toBeVisible();
    await page.getByRole('tab', { name: 'Của org' }).click();
    await adsTile.getByRole('button', { name: `Xem chi tiết ${ADS}` }).click();
    await adsDetails.getByRole('button', { name: 'Xem 2 tài sản' }).click();
    const adAccounts = adsDetails.getByRole('list', { name: 'Tài sản của Trần Minh Anh' });
    await expect(adAccounts.getByRole('listitem')).toHaveCount(2);
    await expect(adAccounts).toContainText('Tài khoản quảng cáo');
    await expect(adAccounts).toContainText('VND');
    await expect(adAccounts).toContainText('USD');
    await expect(adAccounts).toContainText('Đang hoạt động');
    await page.screenshot({ path: test.info().outputPath('04-ads-assets.png'), fullPage: true });
    // Hẹp như điện thoại: danh sách tài sản không tràn ngang.
    await page.setViewportSize({ width: 390, height: 844 });
    const box = await adAccounts.boundingBox();
    expect(box && box.x + box.width).toBeLessThanOrEqual(390);
    await page.screenshot({ path: test.info().outputPath('05-ads-assets-phone.png') });

    // API: mục quảng cáo không bật được tool của họ Page (một server, hai mục).
    const admin = await apiAs(ADMIN);
    const preview = await (await admin.get('connectors/meta-ads/tools')).json();
    const mismatch = await admin.post('connectors/meta-ads/enable', { headers: { 'Idempotency-Key': randomUUID() }, data: {
      expected_template_version: preview.template_version, manifest_digest: preview.manifest_digest,
      tools: ['facebook_publish_post'] } });
    expect(mismatch.status()).toBe(422);
  });

  test('tạo chiến dịch Meta: thẻ duyệt nêu khoản chi, duyệt xong chiến dịch ở trạng thái tạm dừng', {
    tag: ['@goal:J2', '@ns:AP-11'],
  }, async ({ page }) => {
    // Chuẩn bị (API): gắn tool tạo chiến dịch (đã bật ở test trước) cho kb-researcher. Template không khai effect riêng.
    const admin = await apiAs(ADMIN);
    const config = await (await admin.get('agents/kb-researcher/configuration')).json();
    const revision = await admin.post('agents/kb-researcher/configuration-revisions', {
      headers: { 'Idempotency-Key': randomUUID() }, data: {
        name: config.name, description: config.description, role: config.role, instructions: config.instructions,
        model_ref: config.model_ref, skill_ids: config.skill_ids, delegate_agent_ids: config.delegate_agent_ids,
        expected_version: config.version, tool_ids: [...config.tool_ids, 'meta_ads_create_campaign'] } });
    expect(revision.ok(), await revision.text()).toBe(true);

    await loginAs(page, REQUESTER);
    await startConversation(page, 'Tạo chiến dịch quảng cáo mùa thu trên Meta (META-E2E).', 'kb-researcher');

    const dialog = await approveFromConversation(page);
    await expect(dialog).toContainText('Tạo chiến dịch Thu 2026 (tạm dừng)');
    const tool = dialog.getByRole('region', { name: 'Gọi tool ghi ra hệ thống ngoài' });
    await expect(tool).toContainText('meta-ads');
    await expect(tool).toContainText('meta_ads_create_campaign');
    // Bản xem trước của server: ai nhìn thấy, khoản chi theo VND của tài khoản, trần chi và số đã chi.
    await expect(tool.getByTestId('tool-preview-visibility')).toContainText('chưa chạy và chưa chi tiền');
    const spend = tool.getByRole('group', { name: 'Khoản chi nếu duyệt' });
    await expect(spend).toContainText('act_1001');
    await expect(spend).toContainText(/200\.000\s₫ mỗi ngày/);
    await expect(spend).toContainText(/Tối đa khoảng 6\.080\.000\s₫ mỗi tháng/);
    await expect(spend).toContainText(/Trần chi của tài khoản: 50\.000\.000\s₫/);
    await expect(spend).toContainText('Không chi cho tới khi chiến dịch được bật');
    await page.screenshot({ path: test.info().outputPath('06-campaign-approval.png'), fullPage: true });

    await dialog.getByRole('radio', { name: /^Duyệt/ }).check();
    await dialog.getByRole('button', { name: 'Duyệt và cho chạy' }).click();
    await expect(dialog.getByText('Tool đã chạy xong', { exact: true })).toBeVisible();
    await page.screenshot({ path: test.info().outputPath('07-campaign-approved.png'), fullPage: true });
    await dialog.getByRole('button', { name: 'Đóng' }).first().click();
    await expect(page.getByRole('article', { name: `Tin nhắn từ ${RESEARCHER}` })
      .filter({ hasText: 'Đã tạo chiến dịch Thu 2026 ở trạng thái tạm dừng' })).toBeVisible();

    // Audit `tool_call`: bản xem trước cho thẻ duyệt (`preview_ok`) và đúng một lần ghi (allow/ok) sau khi duyệt.
    const connectors = await (await admin.get('admin/connectors')).json();
    const calls = (connectors.recent_calls as { tool_id: string; decision: string; result: string }[])
      .filter((call) => call.tool_id === 'meta_ads_create_campaign').map((call) => `${call.decision}/${call.result}`);
    expect(calls.filter((call) => call === 'allow/ok')).toHaveLength(1);
    expect(calls.every((call) => call === 'allow/ok' || call === 'allow/preview_ok')).toBe(true);
  });
});
