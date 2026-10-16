/**
 * Org đang chọn của người ở nhiều org (Spec 087 §7: org gốc và các space), nhớ trong `sessionStorage` theo người dùng: F5
 * giữ org, tab mới về org gốc. Chỉ là lựa chọn hiển thị; backend vẫn kiểm người dùng là thành viên org đó.
 */

export const ORG_STORAGE_KEY = 'cai-session-org';

export function loadOrg(principalId: string): string | null {
  try {
    const raw = window.sessionStorage.getItem(ORG_STORAGE_KEY);
    const saved = raw ? (JSON.parse(raw) as { user?: unknown; org?: unknown }) : null;
    return saved && saved.user === principalId && typeof saved.org === 'string' ? saved.org : null;
  } catch {
    return null;
  }
}

export function saveOrg(principalId: string, org: string | null): void {
  try {
    if (org) window.sessionStorage.setItem(ORG_STORAGE_KEY, JSON.stringify({ user: principalId, org }));
    else window.sessionStorage.removeItem(ORG_STORAGE_KEY);
  } catch {
    // Storage bị chặn: org chỉ sống trong bộ nhớ.
  }
}
