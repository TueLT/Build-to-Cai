/**
 * Spec 083: link trong chữ của agent tới trang/đối tượng của app — link Markdown có đích `cai:` (`[ticket xin quyền](cai:ticket/3)`,
 * `[tab Role & quyền](cai:page/admin/roles)`). Loại và trang là danh sách đóng (backend dùng cùng danh sách để gỡ link lạ
 * trước khi lưu tin); đích không hợp lệ → null (nơi hiện giữ nhãn thành chữ thường). Agent, skill, `T-n`, `#n` không cần
 * link: chip nhận diện thẳng trong chữ (Spec 082).
 */

export const CAI_PAGE_KEYS = [
  'workspace', 'tasks', 'members', 'tickets', 'overview', 'template',
  'settings', 'settings/connectors', 'settings/approval', 'settings/appearance',
  'admin', 'admin/runs', 'admin/trace', 'admin/approvals', 'admin/connectors', 'admin/roles', 'admin/changes', 'admin/audit',
] as const;

export type CaiPageKey = typeof CAI_PAGE_KEYS[number];

export type CaiTarget =
  | { kind: 'ticket'; number: number }
  | { kind: 'conversation'; id: string }
  | { kind: 'page'; key: CaiPageKey };

const PAGE_KEYS = new Set<string>(CAI_PAGE_KEYS);

/** Đích `cai:` hợp lệ → mô tả; không phải `cai:` hoặc không hợp lệ → null. */
export function parseCaiLink(href: string | null | undefined): CaiTarget | null {
  const match = /^cai:([a-z]+)\/(.+)$/.exec((href ?? '').trim());
  if (!match) return null;
  const [, kind, rest] = match;
  if (kind === 'ticket') return /^[1-9]\d{0,8}$/.test(rest) ? { kind, number: Number(rest) } : null;
  if (kind === 'conversation') return /^[A-Za-z0-9_-]{1,128}$/.test(rest) ? { kind, id: rest } : null;
  if (kind === 'page') return PAGE_KEYS.has(rest) ? { kind, key: rest as CaiPageKey } : null;
  return null;
}

/** Đường dẫn trong app của một đích (tab Quản trị đi qua `state.adminTab` như thông báo; `nonce` để bấm lại vẫn chuyển tab). */
export function caiRoute(target: CaiTarget): { path: string; state?: { adminTab: string; nonce: number } } {
  if (target.kind === 'ticket') return { path: `/tickets/${target.number}` };
  if (target.kind === 'conversation') return { path: `/conversations/${encodeURIComponent(target.id)}` };
  if (target.key.startsWith('admin/')) return { path: '/admin', state: { adminTab: target.key.slice('admin/'.length), nonce: Date.now() } };
  return { path: `/${target.key}` };
}
