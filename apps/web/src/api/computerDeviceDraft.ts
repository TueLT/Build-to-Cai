import { selectConversationComputerDevice } from './client';

/**
 * Máy chọn ở chip ô nhập khi hội thoại chưa có (Spec 173 §5): giữ theo người dùng trong tab, áp cho hội thoại mới ngay
 * sau khi tạo và trước tin nhắn đầu tiên, để lần chạy đầu của agent đã mở trình duyệt đúng máy.
 */
const drafts = new Map<string, string>();
const listeners = new Set<() => void>();

export function draftDevice(devUser: string): string | null {
  return drafts.get(devUser) ?? null;
}

export function setDraftDevice(devUser: string, deviceId: string | null): void {
  if (deviceId) drafts.set(devUser, deviceId);
  else drafts.delete(devUser);
  listeners.forEach((listener) => listener());
}

export function subscribeDraftDevice(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

/** Hội thoại vừa tạo: chọn máy đã giữ (một lần). Lỗi (máy vừa bị ngắt…) thì hội thoại dùng máy cloud, không chặn gửi. */
export async function applyDraftDevice(devUser: string, conversationId: string): Promise<void> {
  const deviceId = draftDevice(devUser);
  if (!deviceId) return;
  setDraftDevice(devUser, null);
  try {
    await selectConversationComputerDevice(conversationId, deviceId, { devUser });
  } catch {
    // Chip của hội thoại đọc lại lựa chọn thật từ server.
  }
}
