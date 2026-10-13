/**
 * Spec của widget trong workspace Intelligent UI (bản dựng thử).
 *
 * Theo hướng Intelligent UI của GPT-6: model không viết HTML tùy ý mà ghép câu trả lời từ một thư viện component có sẵn,
 * và giao diện hiện dần trong lúc model còn đang sinh. Ở cAI, widget là một danh sách khối (block) thuộc thư viện của web;
 * agent chỉ chọn khối và điền dữ liệu, web tự vẽ theo design system. Nhờ vậy widget do người dùng prompt ra vẫn đồng bộ
 * giao diện, không chạy script lạ, và dữ liệu đi qua tool có kiểm quyền như mọi câu trả lời khác.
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

export type WidgetOrigin = 'platform' | 'user';
export type WidgetSize = 's' | 'm' | 'l';

export interface UserWidget {
  id: string;
  title: string;
  /** Câu prompt người dùng đã gõ để tạo widget. */
  prompt: string;
  /** Agent dựng widget. */
  agentId: string;
  /** Widget cũ (spec khối). Widget mới dùng `html`. */
  blocks: WidgetBlock[];
  /** Thẻ HTML do model viết, render trong iframe sandbox (HtmlCard.tsx). */
  html?: string;
  createdAt: string;
  /**
   * running: agent đang lấy dữ liệu · needs_you: agent hỏi lại/xin duyệt trong hội thoại · composing: đang soạn spec ·
   * ready: có spec · failed: lỗi (xem `error`). Widget cũ không có trường này coi như `ready`.
   */
  status?: 'running' | 'needs_you' | 'composing' | 'ready' | 'failed';
  /** Hội thoại riêng của widget với agent dựng (nguồn dữ liệu, mở được để xem/duyệt). */
  conversationId?: string;
  /** Tin prompt của lần dựng gần nhất: kết quả cuối sau tin này mới được soạn. */
  askedMessageId?: string;
  error?: string;
  /** Model và token của lượt soạn spec (không gồm run của agent). */
  composeModel?: string;
  composeTokens?: number;
  /** Trạng thái tương tác của thẻ HTML (việc đã tick, việc thêm, bộ lọc…) do thẻ gửi lên qua `caiCard.saveState`. */
  cardState?: unknown;
}

export interface PoolItem {
  id: string;
  size: WidgetSize;
}

export const SIZE_CLASS: Record<WidgetSize, string> = {
  s: 'col-span-12 md:col-span-6 xl:col-span-4',
  m: 'col-span-12 md:col-span-6',
  l: 'col-span-12',
};
