/**
 * Spec 140 §6 (AC-3): khi hội thoại đang mở trên tab đang hiện, báo server đã thấy tới tin cuối (`POST
 * /conversations/{id}/read`) để danh sách hội thoại bỏ dấu "chưa đọc". Gửi sau một nhịp ngắn và chỉ khi có tin mới hơn mốc
 * đã gửi; lỗi thì bỏ qua (lần có tin mới hoặc lần mở sau gửi lại).
 */
import { useEffect, useRef, useState } from 'react';
import { markConversationRead, type Message } from './client';

const SETTLE_MS = 600;

function useDocumentVisible(): boolean {
  const [visible, setVisible] = useState(() => typeof document === 'undefined' || document.visibilityState !== 'hidden');
  useEffect(() => {
    const update = () => setVisible(document.visibilityState !== 'hidden');
    document.addEventListener('visibilitychange', update);
    return () => document.removeEventListener('visibilitychange', update);
  }, []);
  return visible;
}

export function useMarkConversationRead({ devUser, conversationId, history, active, onMarked }: {
  devUser: string;
  conversationId: string | null | undefined;
  history: Message[];
  active: boolean;
  onMarked: (conversationId: string) => void;
}): void {
  const visible = useDocumentVisible();
  const sent = useRef<{ conversationId: string | null; through: number }>({ conversationId: null, through: -1 });
  const through = history.reduce((max, message) => Math.max(max, message.sequence), -1);
  const onMarkedRef = useRef(onMarked);
  onMarkedRef.current = onMarked;

  useEffect(() => {
    if (!active || !visible || !conversationId || through < 0) return;
    if (sent.current.conversationId === conversationId && sent.current.through >= through) return;
    const timer = window.setTimeout(() => {
      sent.current = { conversationId, through };
      markConversationRead(conversationId, through, { devUser })
        .then(() => onMarkedRef.current(conversationId))
        .catch(() => { sent.current = { conversationId: null, through: -1 }; });
    }, SETTLE_MS);
    return () => window.clearTimeout(timer);
  }, [active, visible, conversationId, through, devUser]);
}
