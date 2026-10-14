/**
 * Kiểu dùng chung của workspace Intelligent UI: cỡ, nguồn gốc widget, và thư viện khối (`WidgetBlock`, vẽ bằng
 * `WidgetBlocks.tsx`) mà widget platform dùng để hiện số liệu theo design system. Thẻ do agent dựng là HTML tĩnh render
 * trong `HtmlCard` (iframe sandbox), lưu ở server theo Spec 068 — không dùng khối.
 */

export type Tone = 'default' | 'good' | 'warn' | 'bad' | 'info';

export type WidgetBlock =
  | { type: 'stats'; items: { label: string; value: string; hint?: string; tone?: Tone }[] }
  | { type: 'bars'; title?: string; unit?: string; items: { label: string; value: number; tone?: Tone }[] }
  | { type: 'progress'; label: string; value: number; max: number; hint?: string; tone?: Tone }
  | { type: 'list'; items: { title: string; meta?: string; tone?: Tone }[] }
  | { type: 'note'; text: string; tone?: Tone }
  /** Nút gửi một prompt về agent; bấm là giao việc như gõ ở ô soạn, đi qua kiểm quyền và duyệt bình thường. */
  | { type: 'actions'; items: { label: string; prompt: string }[] };

/** platform: component của core · user: thẻ cá nhân (agent dựng) · org: thẻ dùng chung của Template (Spec 068 §2). */
export type WidgetOrigin = 'platform' | 'user' | 'org';
/** Cỡ khởi đầu (thẻ Template `default_size`, ghim thẻ mới, nút cỡ nhanh): đổi ra ô lưới bằng `SIZE_GRID`. */
export type WidgetSize = 's' | 'm' | 'l';

/**
 * Lưới của workspace (Spec 068 §1, §5), kiểu `gridPos` của Grafana: 12 cột; hàng cao `ROW_HEIGHT` px, cách nhau
 * `GRID_GAP` px (bằng khoảng cách giữa widget trước đây, `gap-4`). Widget cao `h` hàng chiếm `h·40 + (h−1)·16` px.
 * Biên khớp backend (`api/schemas/workspace.py`): 1 ≤ w ≤ 12, x + w ≤ 12, 1 ≤ h ≤ 24.
 */
export const GRID_COLUMNS = 12;
export const ROW_HEIGHT = 40;
export const GRID_GAP = 16;
export const MAX_ITEM_ROWS = 24;
/** Nhỏ nhất khi kéo đổi cỡ trên UI (backend vẫn nhận 1): 3 cột ≈ 260px ở khung 1100px, 3 hàng = 152px (tiêu đề + vài dòng). */
export const MIN_ITEM_COLUMNS = 3;
export const MIN_ITEM_ROWS = 3;

/** Cỡ khởi đầu → ô lưới. Khớp `SIZE_GRID` của backend (task_services/workspace.py) — sửa một bên thì sửa cả bên kia. */
export const SIZE_GRID: Record<WidgetSize, { w: number; h: number }> = {
  s: { w: 4, h: 6 },
  m: { w: 6, h: 6 },
  l: { w: 12, h: 9 },
};

/** Cỡ trình bày của widget platform theo bề ngang ô (≤ 4 cột: nhỏ, ≤ 8: vừa, còn lại: lớn). */
export function sizeForWidth(w: number): WidgetSize {
  return w <= 4 ? 's' : w <= 8 ? 'm' : 'l';
}

// TODO(main, Grid workspace layout daf9bf32): export này bị bỏ khi đổi sang lưới x/y/w/h nhưng
// IntelligentWorkspaceView.tsx vẫn import — vỡ runtime toàn app (SyntaxError, màn trắng). Khôi phục
// tạm bằng giá trị cũ để chạy được; cần dọn hẳn ở phía dùng `.size`/SIZE_CLASS khi ai đó hoàn tất việc
// chuyển sang lưới thật.
export const SIZE_CLASS: Record<WidgetSize, string> = {
  s: 'col-span-12 md:col-span-6 xl:col-span-4',
  m: 'col-span-12 md:col-span-6',
  l: 'col-span-12',
};
