/**
 * Phiên đăng nhập demo, lưu hoàn toàn ở client, trong `sessionStorage`: F5 giữ phiên, còn tab mới hoặc mở lại
 * trình duyệt thì phải đăng nhập lại (không vào thẳng workspace bằng phiên cũ).
 *
 * Đây **không** phải xác thực: nó chỉ ghi nhớ danh tính demo đang chọn để workspace gửi kèm
 * header `X-Dev-User`. SSO thật thuộc T05; xóa module này khi T05 hoàn thành.
 */

import { DEV_PERSONAS, isKnownPersona, registerPersonas } from '../api/identities';
import type { PersonaId } from '../types/cai-workspace';

export const SESSION_STORAGE_KEY = 'cai-session-user';
/** Tên và org của người mẫu đang dùng: người lấy từ DB (`GET /auth/dev-personas`) không có trong danh sách chép tay, F5
 * cần biết họ trước khi màn đăng nhập tải lại danh sách. */
export const SESSION_PERSONA_KEY = 'cai-session-persona';

function restorePersona(id: string): void {
  if (isKnownPersona(id)) return;
  const raw = window.sessionStorage.getItem(SESSION_PERSONA_KEY);
  if (!raw) return;
  const saved = JSON.parse(raw) as { id?: unknown; name?: unknown; org?: unknown };
  if (saved.id === id && typeof saved.name === 'string' && typeof saved.org === 'string') {
    registerPersonas([{ id, name: saved.name, org: saved.org }]);
  }
}

/** Trả null khi chưa có phiên, giá trị lạ, hoặc sessionStorage không truy cập được. */
export function loadSession(): PersonaId | null {
  try {
    const raw = window.sessionStorage.getItem(SESSION_STORAGE_KEY);
    if (raw) restorePersona(raw);
    return isKnownPersona(raw) ? raw : null;
  } catch {
    return null;
  }
}

export function saveSession(id: PersonaId): void {
  try {
    window.sessionStorage.setItem(SESSION_STORAGE_KEY, id);
    const persona = DEV_PERSONAS[id];
    if (persona) window.sessionStorage.setItem(SESSION_PERSONA_KEY, JSON.stringify({ id, name: persona.name, org: persona.org }));
  } catch {
    // Chế độ riêng tư hoặc storage bị chặn: bỏ qua, phiên chỉ sống trong bộ nhớ.
  }
}

export function clearSession(): void {
  try {
    window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
    window.sessionStorage.removeItem(SESSION_PERSONA_KEY);
  } catch {
    // Như trên.
  }
}
