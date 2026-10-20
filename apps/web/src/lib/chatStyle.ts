import { useSyncExternalStore } from 'react';

/**
 * Style của app (Spec 099), theo từng trình duyệt như bố cục (`lib/chatLayout`; lưu localStorage, lỗi thì mặc định).
 * Chọn riêng với bố cục: mỗi style dùng được với cả ba bố cục.
 * - `minimal` (Style 1, kiểu Slack tối giản): tin không có khung, rê chuột không tô nền; bảng màu xám gốc. Mặc định —
 *   giao diện trước Spec 099.
 * - `bubble` (Style 2, VinUni): bong bóng chat (tin của mình nền Delf Blue chữ trắng, tin người khác và agent nền xám) và
 *   màu VinUni cho hover, mục đang chọn ở sidebar, thẻ, nút.
 * - `ink` (Style 3, "Mực" — hướng A, canvas cAI Style Redesign 20/10/2026): tin như Style 1; sidebar mực, nền giấy ấm, mực
 *   cho trạng thái chọn, cam `--decide` chỉ cho chỗ cần con người quyết định.
 * ConversationView ghi giá trị vào `data-chat-style` (bong bóng; Style 3 dùng nó cho hình xem trước); module này ghi
 * `data-app-style` lên <html> (màu toàn app). CSS trong styles.css đọc hai thuộc tính đó.
 */
export type ChatStyle = 'minimal' | 'bubble' | 'ink';

export const CHAT_STYLE_KEY = 'cai-chat-style';
export const CHAT_STYLES: ChatStyle[] = ['minimal', 'bubble', 'ink'];
const DEFAULT_STYLE: ChatStyle = 'minimal';

function readStored(): ChatStyle {
  try {
    const stored = window.localStorage.getItem(CHAT_STYLE_KEY);
    return CHAT_STYLES.includes(stored as ChatStyle) ? stored as ChatStyle : DEFAULT_STYLE;
  } catch { return DEFAULT_STYLE; }
}

let current: ChatStyle = typeof window === 'undefined' ? DEFAULT_STYLE : readStored();
const listeners = new Set<() => void>();
const notify = () => listeners.forEach((listener) => listener());
const writeDom = () => document.documentElement.setAttribute('data-app-style', current);

if (typeof window !== 'undefined') {
  // Ghi ngay lúc import (trước lần render đầu) để không nháy màu Style 1 khi tải trang.
  writeDom();
  // Đổi ở tab khác thì tab này đổi theo.
  window.addEventListener('storage', (event) => {
    if (event.key !== CHAT_STYLE_KEY) return;
    current = readStored();
    writeDom();
    notify();
  });
}

export function setChatStyle(style: ChatStyle): void {
  current = style;
  try { window.localStorage.setItem(CHAT_STYLE_KEY, style); } catch { /* storage bị chặn: chỉ đổi trong phiên này */ }
  writeDom();
  notify();
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
};

export function useChatStyle(): ChatStyle {
  return useSyncExternalStore(subscribe, () => current, () => DEFAULT_STYLE);
}
