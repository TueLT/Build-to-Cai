import { useSyncExternalStore } from 'react';

/**
 * Kiểu bố cục hội thoại, theo từng trình duyệt (như ngôn ngữ và giao diện sáng/tối; lưu localStorage, lỗi thì dùng mặc định):
 * - `split` (kiểu Messenger): tin của mình căn phải, không avatar; tin người khác căn trái. Mặc định.
 * - `stream` (kiểu Discord): tin của mọi người, kể cả mình, đều căn trái, phân biệt bằng avatar và tên người gửi.
 */
export type ChatLayout = 'split' | 'stream';

export const CHAT_LAYOUT_KEY = 'cai-chat-layout';
export const CHAT_LAYOUTS: ChatLayout[] = ['stream', 'split'];
const DEFAULT_LAYOUT: ChatLayout = 'split';

function readStored(): ChatLayout {
  try { return window.localStorage.getItem(CHAT_LAYOUT_KEY) === 'stream' ? 'stream' : DEFAULT_LAYOUT; } catch { return DEFAULT_LAYOUT; }
}

let current: ChatLayout = typeof window === 'undefined' ? DEFAULT_LAYOUT : readStored();
const listeners = new Set<() => void>();
const notify = () => listeners.forEach((listener) => listener());

if (typeof window !== 'undefined') {
  // Đổi ở tab khác thì tab này đổi theo.
  window.addEventListener('storage', (event) => {
    if (event.key !== CHAT_LAYOUT_KEY) return;
    current = readStored();
    notify();
  });
}

export function setChatLayout(layout: ChatLayout): void {
  current = layout;
  try { window.localStorage.setItem(CHAT_LAYOUT_KEY, layout); } catch { /* storage bị chặn: chỉ đổi trong phiên này */ }
  notify();
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
};

export function useChatLayout(): ChatLayout {
  return useSyncExternalStore(subscribe, () => current, () => DEFAULT_LAYOUT);
}
