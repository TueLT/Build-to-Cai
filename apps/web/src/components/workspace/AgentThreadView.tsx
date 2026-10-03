/**
 * Route `/conversations/<id>/threads/<thread>` (Spec 037). Spec 055 §3: trang trao đổi chỉ xem được thay bằng khung việc
 * của agent hiện toàn trang (cùng nội dung với khung bên phải trong phòng) — link cũ, sidebar và điện thoại vẫn mở được.
 */
import { TaskPanel } from './TaskPanel';

export { ThreadItem, useAgentThread } from './TaskPanel';

export function AgentThreadView({ conversationId, threadId, devUser, onOpenThread, onOpenConversation }: {
  conversationId: string;
  threadId: string;
  devUser: string;
  onOpenThread: (conversationId: string, threadId: string) => void;
  onOpenConversation: (conversationId: string) => void;
}) {
  return (
    <TaskPanel page conversationId={conversationId} threadId={threadId} devUser={devUser}
      onClose={() => onOpenConversation(conversationId)} onOpenThread={(id) => onOpenThread(conversationId, id)} />
  );
}
