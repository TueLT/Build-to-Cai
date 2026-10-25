import { expect, test as base, type Page } from '@playwright/test';
import { EN as TEMPLATE_EDITOR_EN } from '../../../apps/web/src/components/workspace/templateEditor/en';
import { en } from '../../../apps/web/src/i18n/locales/en';
import { vi } from '../../../apps/web/src/i18n/locales/vi';

/**
 * Hành trình J1–J8 ở hai ngôn ngữ và hai cỡ màn hình (check E2 của plan production). `npm run test:e2e:journeys` chạy các
 * test gắn `@goal:J<n>` ở bốn project của playwright.journeys.config.ts (vi/en × desktop/điện thoại), mỗi project trên DB
 * E2E mới. Spec hành trình import `test` từ đây thay cho `@playwright/test`:
 *   - trang mở ở ngôn ngữ của project (localStorage `cai-language`, như người dùng đã chọn trên máy đó);
 *   - chữ giao diện viết bằng tiếng Việt trong `t()`: chạy tiếng Anh thì tra ngược catalog của web app
 *     (apps/web/src/i18n/locales, và bảng riêng của màn Template `templateEditor/en.ts`) ra đúng chữ người dùng thấy.
 *     Dữ liệu (tên agent, tin của model, tên Template) giữ nguyên;
 *   - `openNav()` mở drawer thanh bên trên điện thoại (< 768 px) trước khi bấm mục của nó; desktop không làm gì;
 *   - test viết cho một cỡ màn hình gắn tag `@desktop-only` hoặc `@phone-only`: project cỡ kia bỏ qua nó.
 * Project mặc định của playwright.config.ts không đặt ngôn ngữ: `t()` trả nguyên chữ tiếng Việt, test chạy như cũ.
 */
export type UiLanguage = 'vi' | 'en';

export const test = base.extend<{ uiLanguage: UiLanguage }>({
  uiLanguage: ['vi', { option: true }],
  page: async ({ page, uiLanguage }, use) => {
    await applyLanguage(page, uiLanguage);
    await use(page);
  },
});

/** Trang mở ở ngôn ngữ giao diện cho trước (mặc định của project); dùng cho trang tạo tay từ `browser.newContext()`. */
export async function applyLanguage(page: Page, language: UiLanguage = uiLanguage()): Promise<void> {
  await page.addInitScript((value) => {
    if (!window.localStorage.getItem('cai-language')) window.localStorage.setItem('cai-language', value);
  }, language);
}
export { expect };

type Catalog = { [key: string]: string | Catalog };

function leaves(catalog: Catalog, prefix = ''): [string, string][] {
  return Object.entries(catalog).flatMap(([key, value]) => (typeof value === 'string'
    ? [[`${prefix}${key}`, value] as [string, string]]
    : leaves(value, `${prefix}${key}.`)));
}

const englishByKey = new Map(leaves(en as unknown as Catalog));
const keysByVietnamese = new Map<string, string[]>();
for (const [key, text] of leaves(vi as unknown as Catalog)) {
  keysByVietnamese.set(text, [...(keysByVietnamese.get(text) ?? []), key]);
}
const PLURAL = /_(zero|one|two|few|many|other)$/;

/** Ngôn ngữ giao diện của project đang chạy test (mặc định tiếng Việt). */
export function uiLanguage(): UiLanguage {
  return (test.info().project.use as { uiLanguage?: UiLanguage }).uiLanguage ?? 'vi';
}

/**
 * Mẫu chữ tiếng Anh của một chữ trong catalog vi; nhiều key cùng chữ thì chúng phải cùng bản tiếng Anh (trừ số nhiều).
 * Không có trong catalog thì tra bảng của màn Template (khóa là chính chữ tiếng Việt).
 */
function englishTemplate(vietnamese: string, values: Record<string, string | number>): string {
  const keys = keysByVietnamese.get(vietnamese);
  if (!keys) {
    const editor = TEMPLATE_EDITOR_EN[vietnamese];
    if (editor !== undefined) return editor;
    throw new Error(`"${vietnamese}" không có trong apps/web/src/i18n/locales/vi.ts hay templateEditor/en.ts`);
  }
  let candidates = keys;
  if (typeof values.count === 'number' && keys.some((key) => PLURAL.test(key))) {
    const form = values.count === 1 ? '_one' : '_other';
    candidates = keys.filter((key) => !PLURAL.test(key) || key.endsWith(form));
  }
  const options = [...new Set(candidates.map((key) => englishByKey.get(key)))];
  if (options.length !== 1 || options[0] === undefined) {
    throw new Error(`"${vietnamese}" ứng với nhiều chữ tiếng Anh (${keys.join(', ')}): dùng tKey()`);
  }
  return options[0];
}

function fill(template: string, values: Record<string, string | number>): string {
  return template.replace(/{{\s*(\w+)\s*}}/g, (whole, name: string) => (name in values ? String(values[name]) : whole));
}

/**
 * Chữ giao diện ở ngôn ngữ của project. `vietnamese` là chữ đúng như trong catalog vi (kể cả `{{tên}}`), `values` thế
 * vào chỗ `{{tên}}`; với `count`, chọn dạng số ít/số nhiều như i18next.
 */
export function t(vietnamese: string, values: Record<string, string | number> = {}): string {
  return fill(uiLanguage() === 'vi' ? vietnamese : englishTemplate(vietnamese, values), values);
}

/** Dữ liệu có bản theo ngôn ngữ ngoài catalog của web app (vd tên Template trong thư viện, `library.yaml`). */
export function inLanguage<T>(values: Record<UiLanguage, T>): T {
  return values[uiLanguage()];
}

/** Như `t()` nhưng chọn theo key của catalog, khi một chữ tiếng Việt có nhiều bản tiếng Anh. */
export function tKey(key: string, values: Record<string, string | number> = {}): string {
  const catalog = uiLanguage() === 'vi' ? new Map(leaves(vi as unknown as Catalog)) : englishByKey;
  const template = catalog.get(key);
  if (template === undefined) throw new Error(`Không có key ${key} trong catalog ${uiLanguage()}`);
  return fill(template, values);
}

const escapeRegExp = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/**
 * RegExp cho chữ có phần thay đổi: phần cố định của mẫu khớp đúng; `{{tên}}` có trong `values` khớp đúng giá trị (RegExp
 * thì khớp theo nó), chưa có thì khớp bất kỳ. `start: true` neo ở đầu (vd tên nút "Tài khoản: {{name}}").
 */
export function tPattern(vietnamese: string, values: Record<string, string | number | RegExp> = {},
  { start = false, flags = '' }: { start?: boolean; flags?: string } = {}): RegExp {
  const count = values.count;
  const template = uiLanguage() === 'vi' ? vietnamese
    : englishTemplate(vietnamese, typeof count === 'number' ? { count } : {});
  const parts = template.split(/{{\s*(\w+)\s*}}/);
  const source = parts.map((part, index) => {
    if (index % 2 === 0) return escapeRegExp(part);
    const value = values[part];
    if (value === undefined) return '.*';
    return value instanceof RegExp ? `(?:${value.source})` : escapeRegExp(String(value));
  }).join('');
  return new RegExp(`${start ? '^' : ''}${source}`, flags);
}

/**
 * Số tiền như web app hiển thị (`formatMoney` của apps/web/src/lib/locale.ts: `vi-VN`, tiếng Anh `en-GB`), dạng RegExp để
 * khớp mọi loại khoảng trắng (ICU của Node và của Chromium có thể khác nhau); dùng làm giá trị của `tPattern`.
 */
export function money(amount: number, currency: string): RegExp {
  const text = new Intl.NumberFormat(uiLanguage() === 'en' ? 'en-GB' : 'vi-VN', { style: 'currency', currency }).format(amount);
  return new RegExp(text.split(/\s/).map(escapeRegExp).join('\\s'));
}

/** Điện thoại: cỡ màn hình nhỏ hơn mốc drawer của thanh bên (`max-width: 767px` trong App.tsx). */
export function isPhone(page: Page): boolean {
  return (page.viewportSize()?.width ?? 1280) < 768;
}

/** Điện thoại: mở drawer thanh bên nếu đang đóng (mục điều hướng, agent, nút tài khoản nằm trong đó). */
export async function openNav(page: Page): Promise<void> {
  if (!isPhone(page)) return;
  const sidebar = page.locator('aside.sidebar');
  if (await sidebar.evaluate((element) => element.classList.contains('sidebar-mobile-open'))) return;
  await page.getByRole('button', { name: t('Mở menu'), exact: true }).click();
  await expect(sidebar).toHaveClass(/sidebar-mobile-open/);
}

/** Điện thoại: đóng drawer (bấm nền mờ bên phải drawer) nếu đang mở; desktop không làm gì. */
export async function closeNav(page: Page): Promise<void> {
  if (!isPhone(page)) return;
  const sidebar = page.locator('aside.sidebar');
  if (!(await sidebar.evaluate((element) => element.classList.contains('sidebar-mobile-open')))) return;
  const { width, height } = page.viewportSize() ?? { width: 412, height: 839 };
  await page.locator('.mobile-drawer-backdrop').click({ position: { x: width - 8, y: Math.round(height / 2) } });
  await expect(sidebar).not.toHaveClass(/sidebar-mobile-open/);
}
