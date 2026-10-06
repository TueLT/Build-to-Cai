/**
 * Chỉ báo "đang nhập" của phòng (Spec 060). Hai nửa độc lập:
 * - `useTypingPeers`: nghe frame `conversation.typing` của hội thoại, trả danh sách người khác đang nhập. Frame có thể mất
 *   (không replay), nên mỗi chỉ báo tự hết hạn sau `TYPING_TTL_MS` nếu không có nhịp mới.
 * - `useTypingReporter`: báo cho người khác khi mình đang gõ — nhịp đầu ngay khi bắt đầu gõ, rồi lặp lại mỗi
 *   `TYPING_REPORT_MS` khi còn gõ, và báo thôi khi ô trống, khi gửi tin hoặc khi rời hội thoại. Lỗi mạng bị bỏ qua vì chỉ
 *   báo là tiện ích, không được làm hỏng việc soạn tin.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { setTyping } from './client';
import { useStreamUpdates } from './useWorkspaceStream';

/** Người nhập im lặng quá lâu (mất frame "thôi nhập" hoặc đóng tab) thì chỉ báo tự tắt. */
export const TYPING_TTL_MS = 6000;
/** Nhịp báo lại khi còn gõ; phải nhỏ hơn TTL để chỉ báo không chớp tắt. */
export const TYPING_REPORT_MS = 3000;

export function useTypingPeers(conversationId: string | null, self: string, enabled: boolean): string[] {
  const { subscribeTyping } = useStreamUpdates();
  const [peers, setPeers] = useState<string[]>([]);
  useEffect(() => {
    setPeers([]);
    if (!conversationId || !enabled) return undefined;
    const timers = new Map<string, ReturnType<typeof setTimeout>>();
    const drop = (userId: string) => {
      clearTimeout(timers.get(userId)); timers.delete(userId);
      setPeers((current) => current.filter((id) => id !== userId));
    };
    const unsubscribe = subscribeTyping((event) => {
      if (event.kind === 'reset') {
        timers.forEach((timer) => clearTimeout(timer)); timers.clear(); setPeers([]);
        return;
      }
      const { frame } = event;
      if (frame.conversation_id !== conversationId || frame.user_id === self) return;
      if (!frame.typing) { drop(frame.user_id); return; }
      clearTimeout(timers.get(frame.user_id));
      timers.set(frame.user_id, setTimeout(() => drop(frame.user_id), TYPING_TTL_MS));
      setPeers((current) => current.includes(frame.user_id) ? current : [...current, frame.user_id]);
    });
    return () => { unsubscribe(); timers.forEach((timer) => clearTimeout(timer)); };
  }, [conversationId, self, enabled, subscribeTyping]);
  return peers;
}

/** `typed(value)`: gọi mỗi lần nội dung ô soạn đổi; `stopped()`: gọi khi gửi tin. */
export function useTypingReporter(conversationId: string | null, devUser: string, enabled: boolean) {
  const lastSent = useRef(0);
  const active = useRef(false);
  const send = useCallback((typing: boolean) => {
    if (!conversationId) return;
    void setTyping(conversationId, typing, { devUser }).catch(() => { /* chỉ báo là tiện ích: bỏ qua lỗi */ });
  }, [conversationId, devUser]);
  const stopped = useCallback(() => {
    if (!active.current) return;
    active.current = false; lastSent.current = 0;
    send(false);
  }, [send]);
  const typed = useCallback((value: string) => {
    if (!enabled) return;
    if (!value.trim()) { stopped(); return; }
    const now = Date.now();
    if (active.current && now - lastSent.current < TYPING_REPORT_MS) return;
    active.current = true; lastSent.current = now;
    send(true);
  }, [enabled, send, stopped]);
  // Rời hội thoại (hoặc đóng ô soạn) khi đang gõ dở: báo thôi để người khác không thấy chỉ báo treo.
  useEffect(() => stopped, [conversationId, stopped]);
  return { typed, stopped };
}
