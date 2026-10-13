import type { TemplateWidgetView, WorkspaceLayoutItem } from '../../../api/client';

/**
 * Hàm thuần của bố cục workspace (Spec 068 §4–5): gộp khi hai tab cùng sửa, bố cục mặc định, khớp prompt với thẻ của
 * tổ chức. Tách khỏi component để test không cần DOM.
 */

export type PlatformRef = 'platform:action' | 'platform:overview' | 'platform:agents' | 'platform:recent';

export const PLATFORM_REFS: PlatformRef[] = ['platform:action', 'platform:overview', 'platform:agents', 'platform:recent'];

/** Bố cục platform khi người dùng chưa lưu lần nào; khớp `DEFAULT_PLATFORM_LAYOUT` của backend (task_services/workspace.py). */
export const DEFAULT_PLATFORM_LAYOUT: WorkspaceLayoutItem[] = [
  { ref: 'platform:action', size: 'm' },
  { ref: 'platform:overview', size: 'm' },
  { ref: 'platform:agents', size: 'l' },
];

/** Trần số mục của bố cục (backend trả 422 khi vượt). */
export const MAX_LAYOUT_ITEMS = 50;

/** Bố cục mặc định (nút "Bố cục mặc định"): platform + thẻ của tổ chức khai `default_in_workspace`, như backend. */
export function defaultLayout(templates: TemplateWidgetView[]): WorkspaceLayoutItem[] {
  return [
    ...DEFAULT_PLATFORM_LAYOUT,
    ...templates.filter((card) => card.default_in_workspace).map((card) => ({ ref: card.ref, size: card.default_size })),
  ].slice(0, MAX_LAYOUT_ITEMS);
}

/** Bề ngang (trên lưới 12 cột, màn rộng) của mỗi cỡ widget, khớp `SIZE_CLASS`. */
const SIZE_COLUMNS: Record<WorkspaceLayoutItem['size'], number> = { s: 4, m: 6, l: 12 };

/**
 * "Sắp xếp gọn": giữ **mọi** widget đang hiện (không bỏ thẻ người dùng đã thêm/tạo), chỉ xếp lại cho gọn:
 * platform theo thứ tự mặc định → thẻ của tổ chức theo thứ tự Template → thẻ người dùng tạo theo thứ tự đang có; cỡ về
 * mặc định (platform như bố cục mặc định, thẻ tổ chức theo `default_size`, thẻ cá nhân cỡ vừa). Rồi xếp kín từng hàng 12
 * cột: mỗi hàng lấy lần lượt mục đầu tiên còn vừa chỗ trống, để không còn lỗ giữa hàng.
 */
export function tidyLayout(current: WorkspaceLayoutItem[], templates: TemplateWidgetView[]): WorkspaceLayoutItem[] {
  const shown = new Set(current.map((item) => item.ref));
  const platformSize = new Map(DEFAULT_PLATFORM_LAYOUT.map((item) => [item.ref, item.size]));
  const ordered: WorkspaceLayoutItem[] = [
    ...PLATFORM_REFS.filter((ref) => shown.has(ref)).map((ref) => ({ ref, size: platformSize.get(ref) ?? 'm' })),
    ...templates.filter((card) => shown.has(card.ref)).map((card) => ({ ref: card.ref, size: card.default_size })),
    ...current.filter((item) => item.ref.startsWith('user:')).map((item) => ({ ref: item.ref, size: 'm' as const })),
  ];
  // Mục lạ (không thuộc ba nhóm trên) giữ nguyên ở cuối, không bỏ.
  const known = new Set(ordered.map((item) => item.ref));
  ordered.push(...current.filter((item) => !known.has(item.ref)));
  const rest = [...ordered];
  const packed: WorkspaceLayoutItem[] = [];
  while (rest.length) {
    let free = 12;
    for (let index = 0; index < rest.length && free > 0;) {
      const width = SIZE_COLUMNS[rest[index].size];
      if (width <= free) {
        packed.push(rest[index]);
        free -= width;
        rest.splice(index, 1);
      } else {
        index += 1;
      }
    }
  }
  return packed;
}

export function sameLayout(a: WorkspaceLayoutItem[], b: WorkspaceLayoutItem[]): boolean {
  return a.length === b.length && a.every((item, index) => item.ref === b[index].ref && item.size === b[index].size);
}

/**
 * Gộp ba chiều sau 409: `base` = bản server tab này đã sửa từ đó, `local` = bản tab này muốn lưu, `server` = bản hiện hành
 * (tab khác vừa lưu). Giữ thứ tự của tab này; mục tab khác đã gỡ thì gỡ; mục tab khác vừa thêm thì chèn ở đúng vị trí
 * của nó; cỡ: tab này có đổi thì lấy của tab này, không thì lấy của server. Không mất widget nào tab kia vừa thêm.
 */
export function mergeLayout(
  base: WorkspaceLayoutItem[], local: WorkspaceLayoutItem[], server: WorkspaceLayoutItem[],
): WorkspaceLayoutItem[] {
  const before = new Map(base.map((item) => [item.ref, item]));
  const current = new Map(server.map((item) => [item.ref, item]));
  const mine = new Set(local.map((item) => item.ref));
  const merged: WorkspaceLayoutItem[] = [];
  for (const item of local) {
    const was = before.get(item.ref);
    const now = current.get(item.ref);
    if (was && !now) continue; // tab khác đã gỡ
    merged.push({ ref: item.ref, size: was && now && was.size === item.size ? now.size : item.size });
  }
  server.forEach((item, index) => {
    if (before.has(item.ref) || mine.has(item.ref)) return;
    merged.splice(Math.min(index, merged.length), 0, item);
  });
  return merged.slice(0, MAX_LAYOUT_ITEMS);
}

/** Bỏ dấu, thường hóa, gộp khoảng trắng để so khớp chữ ("Việc cần làm" ~ "viec can lam"). */
export function plainText(text: string): string {
  return text.normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/đ/gi, 'd').toLowerCase()
    .replace(/[^a-z0-9]+/g, ' ').trim();
}

/**
 * Thẻ của tổ chức mà prompt nhắc đúng tên (Spec 068 Q7): prompt chứa trọn tiêu đề thẻ → dùng thẻ đó thay vì nhờ agent dựng
 * thẻ mới. Nhiều thẻ khớp thì lấy tiêu đề dài nhất (cụ thể nhất); tiêu đề quá ngắn không tính để tránh khớp nhầm.
 */
export function matchTemplateCard(prompt: string, cards: TemplateWidgetView[]): TemplateWidgetView | null {
  const text = ` ${plainText(prompt)} `;
  let best: TemplateWidgetView | null = null;
  let bestLength = 0;
  for (const card of cards) {
    const title = plainText(card.title);
    if (title.length < 8 || !text.includes(` ${title} `)) continue;
    if (title.length > bestLength) {
      best = card;
      bestLength = title.length;
    }
  }
  return best;
}
