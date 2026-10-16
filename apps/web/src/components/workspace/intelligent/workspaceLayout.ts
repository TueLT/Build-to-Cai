import { verticalCompactor } from 'react-grid-layout/core';
import type { TemplateArtifactView, WorkspaceLayoutItem } from '../../../api/client';
import { GRID_COLUMNS, MAX_ITEM_ROWS, SIZE_GRID, type WidgetSize } from './widgetSpec';

/**
 * Hàm thuần của bố cục workspace (Spec 068 §1, §4–5): lưới 12 cột, mỗi widget một ô `{ref, x, y, w, h}` và dồn lên chỗ
 * trống phía trên (float up, như Grafana); bố cục mặc định, "Sắp xếp gọn", thêm/ẩn/đổi cỡ, gộp khi hai tab cùng sửa,
 * khớp prompt với thẻ của tổ chức. Tách khỏi component để test không cần DOM.
 */

export type PlatformRef = 'platform:action' | 'platform:overview' | 'platform:agents' | 'platform:recent';

export const PLATFORM_REFS: PlatformRef[] = ['platform:action', 'platform:overview', 'platform:agents', 'platform:recent'];

/**
 * Bố cục platform khi người dùng chưa lưu lần nào (cỡ khởi đầu, xếp bằng `packSizes`); khớp `DEFAULT_PLATFORM_SIZES` của
 * backend (task_services/workspace.py).
 */
export const DEFAULT_PLATFORM_SIZES: [PlatformRef, WidgetSize][] = [
  ['platform:action', 'm'], ['platform:overview', 'm'], ['platform:agents', 'l'],
];

/** Trần số mục của bố cục (backend trả 422 khi vượt). */
export const MAX_LAYOUT_ITEMS = 50;

type Cell = Pick<WorkspaceLayoutItem, 'x' | 'y' | 'w' | 'h'>;

const clamp = (value: number, low: number, high: number) => Math.min(Math.max(Math.round(value) || 0, low), high);

function sameCell(a: Cell, b: Cell): boolean {
  return a.x === b.x && a.y === b.y && a.w === b.w && a.h === b.h;
}

/** Hàng dưới cùng đang có widget (bố cục rỗng: 0). */
export function layoutBottom(items: WorkspaceLayoutItem[]): number {
  return items.reduce((bottom, item) => Math.max(bottom, item.y + item.h), 0);
}

/**
 * Kẹp từng ô vào lưới (1 ≤ w ≤ 12, x + w ≤ 12, 1 ≤ h ≤ 24) rồi dồn lên và gỡ chồng lấn bằng `verticalCompactor` của
 * react-grid-layout — đúng cách lưới tự dồn khi kéo, nên bố cục lưu là bố cục đang thấy. Mục đứng trước trong mảng thắng
 * khi hai mục cùng chỗ. Kết quả theo thứ tự hàng rồi cột (như backend `compact_layout`).
 */
export function compactLayout(items: WorkspaceLayoutItem[]): WorkspaceLayoutItem[] {
  const cells = items.map((item) => {
    const w = clamp(item.w, 1, GRID_COLUMNS);
    return { i: item.ref, x: clamp(item.x, 0, GRID_COLUMNS - w), y: clamp(item.y, 0, Number.MAX_SAFE_INTEGER), w,
      h: clamp(item.h, 1, MAX_ITEM_ROWS) };
  });
  return verticalCompactor.compact(cells, GRID_COLUMNS)
    .map(({ i, x, y, w, h }) => ({ ref: i, x, y, w, h }))
    .sort((a, b) => a.y - b.y || a.x - b.x);
}

/** Bố cục đọc từ server (hoặc vừa gộp): bỏ mục trùng `ref`, kẹp vào lưới, dồn lên. */
export function normalizeLayout(items: WorkspaceLayoutItem[]): WorkspaceLayoutItem[] {
  const seen = new Set<string>();
  return compactLayout(items.filter((item) => !seen.has(item.ref) && seen.add(item.ref)));
}

/** Xếp theo thứ tự, trái sang phải, hết chỗ trong hàng thì xuống hàng, rồi dồn lên; khớp `pack_sizes` của backend. */
export function packSizes(entries: [string, WidgetSize][]): WorkspaceLayoutItem[] {
  const items: WorkspaceLayoutItem[] = [];
  let x = 0;
  let y = 0;
  let rowHeight = 0;
  for (const [ref, size] of entries) {
    const { w, h } = SIZE_GRID[size] ?? SIZE_GRID.m;
    if (x + w > GRID_COLUMNS) { x = 0; y += rowHeight; rowHeight = 0; }
    items.push({ ref, x, y, w, h });
    x += w;
    rowHeight = Math.max(rowHeight, h);
  }
  return compactLayout(items);
}

/** Bố cục mặc định (nút "Bố cục mặc định"): platform + thẻ của tổ chức khai `default_in_workspace`, như backend. */
export function defaultLayout(templates: TemplateArtifactView[]): WorkspaceLayoutItem[] {
  return packSizes([
    ...DEFAULT_PLATFORM_SIZES,
    ...templates.filter((card) => card.default_in_workspace).map((card): [string, WidgetSize] => [card.ref, card.default_size]),
  ].slice(0, MAX_LAYOUT_ITEMS));
}

/**
 * "Sắp xếp gọn": giữ **mọi** widget đang hiện (không bỏ thẻ người dùng đã thêm/tạo), chỉ xếp lại cho gọn:
 * platform theo thứ tự mặc định → thẻ của tổ chức theo thứ tự Template → thẻ người dùng tạo theo thứ tự đang có (hàng
 * rồi cột); cỡ về mặc định (platform như bố cục mặc định, thẻ tổ chức theo `default_size`, thẻ cá nhân cỡ vừa). Rồi xếp
 * kín từng hàng 12 cột: mỗi hàng lấy lần lượt mục đầu tiên còn vừa chỗ trống, để không còn lỗ giữa hàng; cuối cùng dồn lên.
 */
export function tidyLayout(current: WorkspaceLayoutItem[], templates: TemplateArtifactView[]): WorkspaceLayoutItem[] {
  const ordered = [...current].sort((a, b) => a.y - b.y || a.x - b.x);
  const shown = new Set(ordered.map((item) => item.ref));
  const platformSize = new Map<string, WidgetSize>(DEFAULT_PLATFORM_SIZES);
  const rest: { ref: string; w: number; h: number }[] = [
    ...PLATFORM_REFS.filter((ref) => shown.has(ref)).map((ref) => ({ ref, ...SIZE_GRID[platformSize.get(ref) ?? 'm'] })),
    ...templates.filter((card) => shown.has(card.ref)).map((card) => ({ ref: card.ref, ...SIZE_GRID[card.default_size] })),
    ...ordered.filter((item) => item.ref.startsWith('user:')).map((item) => ({ ref: item.ref, ...SIZE_GRID.m })),
  ];
  // Mục lạ (không thuộc ba nhóm trên) giữ cỡ đang có, xếp ở cuối, không bỏ.
  const known = new Set(rest.map((item) => item.ref));
  rest.push(...ordered.filter((item) => !known.has(item.ref)).map(({ ref, w, h }) => ({ ref, w, h })));
  const packed: WorkspaceLayoutItem[] = [];
  let y = 0;
  while (rest.length) {
    let x = 0;
    let rowHeight = 0;
    for (let index = 0; index < rest.length && x < GRID_COLUMNS;) {
      const { ref, w, h } = rest[index];
      if (x + w <= GRID_COLUMNS) {
        packed.push({ ref, x, y, w, h });
        x += w;
        rowHeight = Math.max(rowHeight, h);
        rest.splice(index, 1);
      } else {
        index += 1;
      }
    }
    y += rowHeight;
  }
  return compactLayout(packed);
}

/**
 * Thêm widget (bấm "Thêm" ở thư viện, ghim, thẻ của tổ chức theo prompt): vào góc trên bên trái với cỡ khởi đầu, các
 * widget khác dời xuống rồi dồn lên — như backend `pin_to_top`. Đã có trong bố cục thì giữ nguyên.
 */
export function placeAtTop(current: WorkspaceLayoutItem[], ref: string, size: WidgetSize): WorkspaceLayoutItem[] {
  if (current.some((item) => item.ref === ref)) return current;
  const { w, h } = SIZE_GRID[size] ?? SIZE_GRID.m;
  return compactLayout([{ ref, x: 0, y: 0, w, h }, ...current.map((item) => ({ ...item, y: item.y + h }))]);
}

/** Đặt widget vào ô `cell` (thả từ thư viện vào lưới); widget đang ở chỗ đó bị đẩy xuống. Đã có thì dời sang ô mới. */
export function placeAt(current: WorkspaceLayoutItem[], ref: string, cell: Cell): WorkspaceLayoutItem[] {
  return compactLayout([{ ref, ...cell }, ...current.filter((item) => item.ref !== ref)]);
}

/** Ẩn widget: gỡ khỏi bố cục, widget bên dưới dồn lên. */
export function removeItem(current: WorkspaceLayoutItem[], ref: string): WorkspaceLayoutItem[] {
  return compactLayout(current.filter((item) => item.ref !== ref));
}

/** Nút cỡ nhanh (s/m/l, đường bàn phím): đặt `w`/`h` theo `SIZE_GRID`, giữ hàng của widget, widget vướng thì dời xuống. */
export function resizeItem(current: WorkspaceLayoutItem[], ref: string, size: WidgetSize): WorkspaceLayoutItem[] {
  const item = current.find((entry) => entry.ref === ref);
  if (!item) return current;
  const { w, h } = SIZE_GRID[size];
  return compactLayout([{ ...item, x: Math.min(item.x, GRID_COLUMNS - w), w, h },
    ...current.filter((entry) => entry.ref !== ref)]);
}

/**
 * Áp ô lưới sau khi kéo/đổi cỡ trên lưới (`cells`: các widget lưới đang vẽ) vào bố cục hiện có. Mục không vẽ trên lưới
 * (vd. thẻ tab khác vừa ghim mà tab này chưa tải) giữ nguyên, không bị mất khi lưu.
 */
export function applyCells(current: WorkspaceLayoutItem[], cells: WorkspaceLayoutItem[]): WorkspaceLayoutItem[] {
  const moved = new Map(cells.map((cell) => [cell.ref, cell]));
  return compactLayout([...cells.filter((cell) => current.some((item) => item.ref === cell.ref)),
    ...current.filter((item) => !moved.has(item.ref))]);
}

/** Cùng tập widget và cùng ô (không tính thứ tự trong mảng). */
export function sameLayout(a: WorkspaceLayoutItem[], b: WorkspaceLayoutItem[]): boolean {
  if (a.length !== b.length) return false;
  const cells = new Map(b.map((item) => [item.ref, item]));
  return a.every((item) => { const other = cells.get(item.ref); return Boolean(other) && sameCell(item, other!); });
}

/**
 * Gộp ba chiều sau 409: `base` = bản server tab này đã sửa từ đó, `local` = bản tab này muốn lưu, `server` = bản hiện hành
 * (tab khác vừa lưu). Theo từng widget: tab này có đổi ô (vị trí hoặc cỡ) thì giữ ô của tab này, không thì lấy ô của
 * server; mục tab khác đã gỡ thì gỡ; mục tab khác vừa thêm thì thêm với ô của nó (thắng khi trùng chỗ, vì widget mới ghim
 * nằm góc trên trái); rồi dồn lên. Không mất widget nào tab kia vừa thêm.
 */
export function mergeLayout(
  base: WorkspaceLayoutItem[], local: WorkspaceLayoutItem[], server: WorkspaceLayoutItem[],
): WorkspaceLayoutItem[] {
  const before = new Map(base.map((item) => [item.ref, item]));
  const current = new Map(server.map((item) => [item.ref, item]));
  const mine = new Set(local.map((item) => item.ref));
  const added = server.filter((item) => !before.has(item.ref) && !mine.has(item.ref));
  const kept: WorkspaceLayoutItem[] = [];
  for (const item of local) {
    const was = before.get(item.ref);
    const now = current.get(item.ref);
    if (was && !now) continue; // tab khác đã gỡ
    kept.push(was && now && sameCell(was, item) ? now : item);
  }
  return compactLayout([...added, ...kept]).slice(0, MAX_LAYOUT_ITEMS);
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
export function matchTemplateCard(prompt: string, cards: TemplateArtifactView[]): TemplateArtifactView | null {
  const text = ` ${plainText(prompt)} `;
  let best: TemplateArtifactView | null = null;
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
