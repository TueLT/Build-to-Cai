import { expect, test, type Page } from '@playwright/test';
import { approveFromConversation, newConversation, openConnections, startConversation, toasts } from './support/workspace';

/**
 * Spec 163 (north star ON-7, AP-4): trợ lý quản trị của tổ chức mới dùng Google Drive của tổ chức. Tạo org bằng Google giả
 * (như hành trình J1) → Spec 175: tổ chức mới ở chế độ Của từng người, admin đổi sang Dùng chung ở Cài đặt › Kết nối (lần
 * đầu: version 0) → nhờ trợ lý đọc tài liệu trên Drive công ty khi tài khoản Google của org chưa kết nối → thẻ "Kết
 * nối" dưới câu trả lời → đăng nhập ở cửa sổ con (màn đồng ý giả của server Google chế độ fake) → "Làm tiếp" → trợ lý đọc
 * được. Nhờ lưu bản tóm tắt lên Drive → thẻ duyệt tạo file → duyệt → tool chạy. Trang Kết nối: connector đã bật vẫn "Thêm
 * tool" (tool đã bật hiện "đã bật"). Spec 176: nhờ dựng bản đồ tài liệu từ hai thư mục Drive → trợ lý liệt kê từng thư
 * mục → thẻ duyệt sửa Template (skill `ban-do-xe-dien` mới, gắn cho trợ lý) → duyệt → hỏi bằng `/ban-do-xe-dien`: trợ lý đọc
 * thư mục trong bản đồ và dẫn nguồn. Model scripted: tests/e2e/model-scripts/admin-drive.json.
 */
const RUN = Date.now().toString(36);
const EMAIL = `drive-${RUN}@example.test`;
const NAME = 'Trần Văn Quản Trị';
const ORG_NAME = `Công ty Drive ${RUN}`;
const ASSISTANT = 'Admin assistant';
const ORG_DRIVE = 'Google Workspace';

/** Đăng nhập Google giả, tạo tổ chức từ Template khởi đầu, vào thẳng workspace (như J1, Spec 174). */
async function signUp(page: Page): Promise<void> {
  await page.goto('/login');
  await page.getByRole('link', { name: 'Đăng nhập bằng Google' }).click();
  await page.getByLabel('Email').fill(EMAIL);
  await page.getByLabel('Tên').fill(NAME);
  await page.getByRole('button', { name: 'Tiếp tục' }).click();
  const form = page.getByRole('form', { name: 'Tạo tổ chức' });
  await form.getByRole('radiogroup', { name: 'Bắt đầu với' }).getByRole('radio', { name: /Khởi đầu với trợ lý quản trị/ }).check();
  await form.getByLabel('Tên tổ chức').fill(ORG_NAME);
  await form.getByRole('button', { name: 'Tạo tổ chức' }).click();
  await expect(page).toHaveURL(/\/overview/);
  await expect(page.getByRole('button', { name: `Tài khoản: ${NAME}` })).toBeVisible();
}

/** Hoạt động của các lượt trong hội thoại hiện tại (bằng cookie phiên của trình duyệt): bước gọi tool theo thứ tự lượt. */
async function toolSteps(page: Page, toolId: string): Promise<{ status: string; connection_needed: unknown }[][]> {
  const conversationId = new URL(page.url()).pathname.split('/').pop();
  return page.evaluate(async ({ conversationId, toolId }) => {
    const get = async (path: string) => (await fetch(`/api/v1/${path}`)).json();
    const requests = (await get(`conversations/${conversationId}/requests`)).items
      .sort((a: { enqueue_sequence: number }, b: { enqueue_sequence: number }) => a.enqueue_sequence - b.enqueue_sequence);
    const steps = [];
    for (const item of requests) {
      const activity = (await get(`runs/${item.run_id}/activity`)).items as
        { kind: string; tool_id: string; status: string; connection_needed: unknown }[];
      steps.push(activity.filter((step) => step.kind === 'tool_call' && step.tool_id === toolId)
        .map(({ status, connection_needed }) => ({ status, connection_needed })));
    }
    return steps;
  }, { conversationId, toolId });
}

test('trợ lý quản trị đọc và lưu Drive của tổ chức: thẻ Kết nối, Làm tiếp, thẻ duyệt tạo file, Thêm tool, bản đồ tài liệu', {
  tag: ['@goal:H2', '@ns:ON-7', '@ns:AP-4'],
}, async ({ page }) => {
  // Hành trình gồm ba run agent, một effect ghi và một effect cập nhật Template; hai stack local có thể vượt trần chung 120 giây.
  test.setTimeout(240_000);
  await signUp(page);
  // Spec 175: tổ chức mới theo mặc định Của từng người; spec này đi đường tài khoản Google của tổ chức (đường cá nhân:
  // connect-card.spec.ts, consent-card.spec.ts).
  await openConnections(page);
  await page.getByRole('tab', { name: 'Khám phá' }).click();
  const grid = page.getByRole('list', { name: 'Danh mục connector' });
  await grid.getByRole('region', { name: ORG_DRIVE }).getByRole('button', { name: `Xem chi tiết ${ORG_DRIVE}` }).click();
  const modes = page.getByRole('dialog', { name: ORG_DRIVE, exact: true }).getByRole('group', { name: 'Agent dùng tài khoản nào' });
  await expect(modes.getByRole('radio', { name: /Của từng người/ })).toBeChecked();
  await modes.getByRole('radio', { name: /Dùng chung của tổ chức/ }).click(); // mở hộp xác nhận, radio chỉ đổi sau khi xác nhận
  await page.getByRole('dialog', { name: 'Đổi sang "Dùng chung của tổ chức"?' }).getByRole('button', { name: 'Đổi chế độ' }).click();
  await expect(toasts(page).getByText('Đã đổi sang "Dùng chung của tổ chức".')).toBeVisible();
  await page.keyboard.press('Escape');
  await page.goto('/overview');

  // 1. Tài khoản Google của org chưa kết nối: lời gọi drive_search báo cần kết nối → thẻ Kết nối cho admin.
  await startConversation(page, 'Đọc quy trình máy in trên Drive công ty rồi dựng skill (ADMIN-DRIVE-E2E).', 'admin-assistant');
  const answer = page.getByRole('article', { name: `Tin nhắn từ ${ASSISTANT}` })
    .filter({ hasText: 'cần kết nối tài khoản Google của tổ chức' });
  const card = answer.getByRole('region', { name: `Cần kết nối ${ORG_DRIVE} để làm tiếp` });
  await expect(card).toBeVisible({ timeout: 60_000 });
  await expect(card).toContainText(`Agent dùng tài khoản ${ORG_DRIVE} chung của tổ chức`);
  await page.screenshot({ path: test.info().outputPath('01-connect-card.png') });

  // 2. Kết nối tài khoản org ở cửa sổ con (màn đồng ý giả), rồi Làm tiếp: trợ lý đọc được Drive của tổ chức.
  const [popup] = await Promise.all([page.waitForEvent('popup'), card.getByRole('button', { name: 'Kết nối' }).click()]);
  await popup.getByRole('link', { name: /^Cho phép bằng / }).first().click();
  await popup.waitForEvent('close');
  const connected = answer.getByRole('region', { name: `Đã kết nối ${ORG_DRIVE}` });
  await expect(connected).toBeVisible();
  await connected.getByRole('button', { name: 'Làm tiếp' }).click();
  await expect(page.getByText(`Mình đã kết nối ${ORG_DRIVE}, làm tiếp việc vừa rồi nhé.`)).toBeVisible();
  const read = page.getByRole('article', { name: `Tin nhắn từ ${ASSISTANT}` })
    .filter({ hasText: 'Đã đọc tài liệu trên Drive của tổ chức (ADMIN-DRIVE-E2E)' });
  await expect(read).toBeVisible({ timeout: 60_000 });
  await expect(read.getByTestId('connect-card')).toHaveCount(0);
  expect(await toolSteps(page, 'drive_search')).toMatchObject([
    [{ status: 'error', connection_needed: { connector_id: 'google-workspace', account: 'org', reason: 'not_connected' } }],
    [{ status: 'ok', connection_needed: null }],
  ]);
  await page.screenshot({ path: test.info().outputPath('02-read-org-drive.png'), fullPage: true });

  // 3. Lưu lên Drive: thẻ duyệt tạo file (approval: human) → admin duyệt → tool ghi chạy bằng tài khoản org.
  const composer = page.getByRole('combobox', { name: 'Nhập yêu cầu gửi cho agent…' });
  await composer.fill('Lưu bản tóm tắt quy trình lên Drive công ty (ADMIN-DRIVE-SAVE-E2E).');
  await composer.press('Enter');
  const dialog = await approveFromConversation(page);
  await expect(dialog).toContainText('Lưu tóm tắt quy trình máy in lên Drive');
  const tool = dialog.getByRole('region', { name: 'Gọi tool ghi ra hệ thống ngoài' });
  await expect(tool).toContainText('google-workspace');
  await expect(tool).toContainText('drive_create_file');
  await page.screenshot({ path: test.info().outputPath('03-create-file-approval.png'), fullPage: true });
  await dialog.getByRole('radio', { name: /^Duyệt/ }).check();
  await dialog.getByRole('button', { name: 'Duyệt và cho chạy' }).click();
  await expect(dialog.getByText('Tool đã chạy xong', { exact: true })).toBeVisible();
  await dialog.getByRole('button', { name: 'Đóng' }).first().click();
  await expect(page.getByRole('article', { name: `Tin nhắn từ ${ASSISTANT}` })
    .filter({ hasText: 'Đã lưu bản tóm tắt quy trình máy in lên Drive của tổ chức' })).toBeVisible({ timeout: 60_000 });

  // Màn hình điện thoại, giao diện tối: thẻ Kết nối không tràn ngang.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: 'dark' });
  await connected.scrollIntoViewIfNeeded();
  const box = await connected.boundingBox();
  expect(box && box.x + box.width).toBeLessThanOrEqual(390);
  await page.screenshot({ path: test.info().outputPath('04-phone-dark.png') });
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.emulateMedia({ colorScheme: 'light' });

  // 4. Trang Kết nối: connector đã bật vẫn thêm được tool; tool đã bật hiện "đã bật", không chọn lại được.
  await openConnections(page);
  await page.getByRole('tab', { name: 'Của org' }).click();
  const google = grid.getByRole('region', { name: ORG_DRIVE });
  await google.getByRole('button', { name: `Xem chi tiết ${ORG_DRIVE}` }).click();
  const details = page.getByRole('dialog', { name: ORG_DRIVE, exact: true });
  await expect(details).toContainText('drive_create_file');
  await details.getByRole('button', { name: 'Thêm tool', exact: true }).click();
  const picker = page.getByRole('dialog', { name: `Thêm tool cho ${ORG_DRIVE}` });
  for (const name of ['drive_search', 'drive_read', 'drive_create_file']) {
    const box = picker.getByRole('checkbox', { name, exact: true });
    await expect(box).toBeDisabled();
    await expect(box).toBeChecked();
  }
  await expect(picker.getByText('đã bật', { exact: true }).first()).toBeVisible();
  const sheets = picker.getByRole('checkbox', { name: 'sheets_read', exact: true });
  await expect(sheets).toBeEnabled();
  await expect(sheets).toBeChecked();
  await page.screenshot({ path: test.info().outputPath('05-add-tools.png'), fullPage: true });
  await picker.getByRole('button', { name: 'Thêm tool đã chọn' }).click();
  await expect(page.getByRole('region', { name: 'Thông báo trạng thái' }).getByText('Đã lưu Template version')).toBeVisible();
  await google.getByRole('button', { name: `Xem chi tiết ${ORG_DRIVE}` }).click();
  await expect(details).toContainText('sheets_read');
  await page.screenshot({ path: test.info().outputPath('06-tools-added.png'), fullPage: true });
  await page.keyboard.press('Escape');
  await expect(details).toBeHidden();

  // 5. Spec 176: bản đồ tài liệu. Hai lời gọi drive_list (mỗi thư mục một lần) rồi một thẻ duyệt sửa Template.
  await startConversation(page, 'Dựng bản đồ tài liệu xe điện từ thư mục 00_chung và ha_tang_sac cho trợ lý (ADMIN-MAP-E2E).',
    'admin-assistant');
  const map = await approveFromConversation(page);
  const update = map.getByRole('region', { name: 'Thay đổi Template' });
  await expect(update.getByText('skills/ban-do-xe-dien/SKILL.md', { exact: true })).toBeVisible();
  await expect(update.getByText('agents/admin-assistant.yaml', { exact: true })).toBeVisible();
  await expect(update.getByLabel('skills/ban-do-xe-dien/SKILL.md')).toContainText('| ha_tang_sac | https://drive.google.com/drive/folders/fake-folder-gsm-ha-tang-sac |');
  await expect(update.getByLabel('agents/admin-assistant.yaml')).toContainText('+- ban-do-xe-dien');
  expect(await toolSteps(page, 'drive_list')).toMatchObject([[{ status: 'ok' }, { status: 'ok' }]]);
  await page.screenshot({ path: test.info().outputPath('07-map-approval.png'), fullPage: true });
  await map.getByRole('radio', { name: /^Duyệt/ }).check();
  await map.getByRole('button', { name: 'Duyệt và cho chạy' }).click();
  await expect(map.getByText('Đã chuyển việc', { exact: true })).toBeVisible();
  await map.getByRole('button', { name: 'Đóng' }).first().click();
  await expect(page.getByRole('article', { name: `Tin nhắn từ ${ASSISTANT}` })
    .filter({ hasText: 'Đã gắn bản đồ tài liệu xe điện cho Admin assistant' })).toBeVisible({ timeout: 60_000 });

  // Dùng bản đồ: menu "/" có skill mới; trợ lý liệt kê thư mục trạm sạc, đọc quy định và dẫn nguồn.
  await newConversation(page, 'admin-assistant');
  await composer.fill('/');
  await page.getByRole('listbox', { name: 'Skill của agent' }).getByRole('option', { name: /\/ban-do-xe-dien/ }).click();
  await composer.pressSequentially('Trạm sạc có quy định gì? (ADMIN-MAP-USE-E2E)');
  await composer.press('Enter');
  const mapped = page.getByRole('article', { name: `Tin nhắn từ ${ASSISTANT}` })
    .filter({ hasText: 'Theo bản đồ ban-do-xe-dien: quy định trạm sạc nằm ở thư mục ha_tang_sac' });
  await expect(mapped).toBeVisible({ timeout: 60_000 });
  expect(await toolSteps(page, 'drive_read')).toMatchObject([[{ status: 'ok' }]]);
  await page.screenshot({ path: test.info().outputPath('08-map-used.png'), fullPage: true });
});
