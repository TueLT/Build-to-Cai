import { randomUUID } from 'node:crypto';
import { expect, t, test, tKey, tPattern } from './support/journey';
import { apiAs, loginAs, openConnections, setAccountMode, toasts } from './support/workspace';

/**
 * Spec 131 §5 (north star AP-1, AP-2; hành trình J2) trên server Google chế độ fake (OAuth giả, trang Picker giả, không
 * gọi Google), org `_sample_b`, Google ở chế độ Của từng người (Spec 175): thành viên kết nối tài khoản Google của mình ở
 * Cài đặt › Kết nối → dòng tài khoản mời
 * "Chọn file cho cAI" → trang chọn file mở ở cửa sổ con → đánh dấu một file và một thư mục, bấm Chọn → cửa sổ con tự
 * đóng, thông báo số mục đã thêm → danh sách tài sản mở sẵn với file Drive, thư mục Drive "cAI đọc cả thư mục" và link
 * mở file ở Google Drive. API `/my/{connector}/assets` trả đúng các mục đó. Người dùng chưa có tài khoản cá nhân nào
 * (không đụng tài khoản của người mẫu mà spec khác dùng). Trang Picker giả và màn đồng ý giả là trang của server (chỉ
 * tiếng Việt), tên connector và tên file là dữ liệu: không dịch.
 */
const ADMIN = 'user-b-admin';
const MEMBER = 'user-b-desk-deputy';
const PERSONAL = 'google-workspace';
/** Tên connector lấy từ danh mục connector của deployment (dữ liệu, không dịch). */
const NAME = 'Google Workspace';
const DOC = 'Quy trình xử lý sự cố máy in mạng (tổng hợp)';
const FOLDER = 'GSM (thư mục tổng hợp)';

test('thành viên chọn file Google Drive cho cAI bằng trang chọn file (Google Picker giả)', {
  tag: ['@goal:J2', '@ns:AP-1', '@ns:AP-2'],
}, async ({ page }) => {
  // Chuẩn bị (API): Google ở chế độ Của từng người; admin bật Google nếu spec trước chưa bật (danh mục E2E khai
  // `picker: true`).
  await setAccountMode(ADMIN, PERSONAL, 'personal');
  const admin = await apiAs(ADMIN);
  const listing = (await (await admin.get('connectors')).json()).items as { connector_id: string; enabled: boolean;
    picker: boolean }[];
  const personal = listing.find((item) => item.connector_id === PERSONAL);
  expect(personal?.picker).toBe(true);
  if (!personal?.enabled) {
    const preview = await (await admin.get(`connectors/${PERSONAL}/tools`)).json();
    const enabled = await admin.post(`connectors/${PERSONAL}/enable`, { headers: { 'Idempotency-Key': randomUUID() },
      data: { expected_template_version: preview.template_version, manifest_digest: preview.manifest_digest,
        tools: ['drive_search'] } });
    expect(enabled.status(), await enabled.text()).toBe(200);
  }

  // 1. Thành viên kết nối tài khoản cá nhân (màn đồng ý giả của connector kit) rồi quay về Cài đặt › Kết nối.
  await loginAs(page, MEMBER);
  await openConnections(page);
  const card = page.getByRole('region', { name: t('Tài khoản của bạn'), exact: true }).getByRole('region', { name: NAME });
  await card.getByRole('button', { name: tKey('connections.connect'), exact: true }).click();
  await page.getByRole('dialog').getByRole('button', { name: t('Tiếp tục đăng nhập') }).click();
  await page.getByRole('link', { name: /^Cho phép bằng / }).first().click();
  await page.waitForURL(/127\.0\.0\.1:\d+\/settings\/connectors/);
  await expect(toasts(page).getByText(t('Đã kết nối tài khoản.'))).toBeVisible();
  const row = card.getByRole('list', { name: t('Tài khoản đã kết nối của {{name}}', { name: NAME }) })
    .getByRole('listitem').first();
  await expect(row).toContainText(t('Chưa chọn file nào cho cAI.'));
  const choose = row.getByRole('button', { name: tPattern('Chọn file Google Drive cho cAI bằng {{label}}', {},
    { start: true }) });
  await expect(choose).toHaveClass(/primary/);
  await page.screenshot({ path: test.info().outputPath('01-connected-no-files.png') });

  // 2. Trang chọn file ở cửa sổ con: đánh dấu một file và một thư mục, bấm Chọn → cửa sổ con gửi kết quả về rồi đóng.
  const [popup] = await Promise.all([page.waitForEvent('popup'), choose.click()]);
  await expect(row.getByRole('status')).toHaveText(t('Đang chờ bạn chọn file ở cửa sổ mới…'));
  await expect(popup.getByRole('heading', { name: 'Chọn file cho cAI (giả lập)' })).toBeVisible();
  const files = popup.getByRole('list', { name: 'File trong Google Drive (giả lập)' });
  await files.getByRole('checkbox', { name: DOC }).check();
  await files.getByRole('checkbox', { name: FOLDER }).check();
  await popup.screenshot({ path: test.info().outputPath('02-picker-popup.png') });
  await Promise.all([popup.waitForEvent('close'), popup.getByRole('button', { name: 'Chọn' }).click()]);
  await expect(toasts(page).getByText(t('Đã thêm {{count}} mục cho cAI.', { count: 2 }))).toBeVisible();
  await expect(row.getByRole('status')).toHaveCount(0);

  // 3. Danh sách tài sản mở sẵn: loại, trạng thái bằng chữ, tên là link mở ở Google Drive (tab mới).
  const assets = row.getByRole('list', { name: tPattern('Tài sản của {{label}}', {}, { start: true }) });
  const doc = assets.getByRole('listitem').filter({ hasText: DOC });
  await expect(doc).toContainText(t('File Drive'));
  await expect(doc.getByRole('link', { name: DOC })).toHaveAttribute('href', /^https:\/\//);
  await expect(doc.getByRole('link', { name: DOC })).toHaveAttribute('target', '_blank');
  const folder = assets.getByRole('listitem').filter({ hasText: FOLDER });
  await expect(folder).toContainText(t('Thư mục Drive'));
  await expect(folder).toContainText(t('cAI đọc cả thư mục'));
  await expect(row).toContainText(t('Agent đọc được những file và thư mục này qua tài khoản trên, cùng file agent tự tạo. Muốn thêm, bấm Chọn file cho cAI.'));
  await expect(row.getByRole('button', { name: t('Ẩn mục đã chọn') })).toHaveAttribute('aria-expanded', 'true');
  // Đã có file: nút chọn thêm không còn là nút chính.
  await expect(choose).not.toHaveClass(/primary/);
  await page.screenshot({ path: test.info().outputPath('03-files-picked.png') });

  // API: tài sản của tài khoản cá nhân là đúng hai mục vừa chọn (thư mục: cAI đọc cả bên trong).
  const member = await apiAs(MEMBER);
  const mine = await (await member.get(`connectors/my/${PERSONAL}/assets`)).json();
  expect(mine.assets.map((item: { id: string; kind: string; status?: string | null }) => [item.id, item.kind,
    item.status ?? null]).sort()).toEqual([['fake-doc-quy-trinh-may-in', 'drive_file', null],
    ['fake-folder-gsm', 'drive_folder', 'listed']]);

  // Màn hình điện thoại, giao diện tối: dòng tài khoản không tràn ngang.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: 'dark' });
  // Thu viewport làm sidebar trượt ra thành drawer đóng (240ms): chờ xong để ảnh không dính sidebar đang trượt.
  await expect(page.locator('.sidebar')).toBeHidden();
  await row.scrollIntoViewIfNeeded();
  const box = await row.boundingBox();
  expect(box && box.x + box.width).toBeLessThanOrEqual(390);
  await page.screenshot({ path: test.info().outputPath('04-phone-dark.png') });
});
