/**
 * Phiên đăng nhập demo, lưu hoàn toàn ở client.
 *
 * Đây **không** phải xác thực: nó chỉ ghi nhớ danh tính demo đang chọn để workspace gửi kèm
 * header `X-Dev-User`. SSO thật thuộc T05; xóa module này khi T05 hoàn thành.
 */

import { DEV_PERSONAS } from '../api/identities';
import type { PersonaId } from '../types/cai-workspace';

export const SESSION_STORAGE_KEY = 'cai-session-user';

function isPersonaId(value: unknown): value is PersonaId {
  return typeof value === 'string' && Object.prototype.hasOwnProperty.call(DEV_PERSONAS, value);
}

/** Trả null khi chưa có phiên, giá trị lạ, hoặc localStorage không truy cập được. */
export function loadSession(): PersonaId | null {
  try {
    const raw = window.localStorage.getItem(SESSION_STORAGE_KEY);
    return isPersonaId(raw) ? raw : null;
  } catch {
    return null;
  }
}

export function saveSession(id: PersonaId): void {
  try {
    window.localStorage.setItem(SESSION_STORAGE_KEY, id);
  } catch {
    // Chế độ riêng tư hoặc storage bị chặn: bỏ qua, phiên chỉ sống trong bộ nhớ.
  }
}

export function clearSession(): void {
  try {
    window.localStorage.removeItem(SESSION_STORAGE_KEY);
  } catch {
    // Như trên.
  }
}
