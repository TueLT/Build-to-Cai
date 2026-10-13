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
export type WidgetSize = 's' | 'm' | 'l';

export const SIZE_CLASS: Record<WidgetSize, string> = {
  s: 'col-span-12 md:col-span-6 xl:col-span-4',
  m: 'col-span-12 md:col-span-6',
  l: 'col-span-12',
};
