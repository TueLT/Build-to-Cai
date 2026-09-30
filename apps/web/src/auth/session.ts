/**
 * Phiên đăng nhập demo, lưu hoàn toàn ở client, trong `sessionStorage`: F5 giữ phiên, còn tab mới hoặc mở lại
 * trình duyệt thì phải đăng nhập lại (không vào thẳng workspace bằng phiên cũ).
 *
 * Đây **không** phải xác thực: nó chỉ ghi nhớ danh tính demo đang chọn để workspace gửi kèm
 * header `X-Dev-User`. SSO thật thuộc T05; xóa module này khi T05 hoàn thành.
 */

import { isKnownPersona } from '../api/identities';
import type { PersonaId } from '../types/cai-workspace';

export const SESSION_STORAGE_KEY = 'cai-session-user';

/** Trả null khi chưa có phiên, giá trị lạ, hoặc sessionStorage không truy cập được. */
export function loadSession(): PersonaId | null {
  try {
    const raw = window.sessionStorage.getItem(SESSION_STORAGE_KEY);
    return isKnownPersona(raw) ? raw : null;
  } catch {
    return null;
  }
}

export function saveSession(id: PersonaId): void {
  try {
    window.sessionStorage.setItem(SESSION_STORAGE_KEY, id);
  } catch {
    // Chế độ riêng tư hoặc storage bị chặn: bỏ qua, phiên chỉ sống trong bộ nhớ.
  }
}

export function clearSession(): void {
  try {
    window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
  } catch {
    // Như trên.
  }
}
