export type NavPage = 'workspace' | 'conversation' | 'tasks' | 'activity' | 'members' | 'overview' | 'admin' | 'template' | 'library' | 'settings' | 'tickets' | 'help' | 'inbox';

/**
 * Danh tính tạm của môi trường local: giá trị dùng làm header `X-Dev-User`.
 * Là principal thật của people file (`configs/environments/local/people-green-sm.yaml`; test: `backend/tests/fixtures/people/people.yaml`), không phải persona UI.
 */
export type PersonaId = string;

export interface Persona {
  id: PersonaId;
  name: string;
  full: string;
  initials: string;
  /** Hiển thị đúng giá trị X-Dev-User để người dùng biết đang gọi API bằng danh tính nào. */
  role: string;
  /** Org của người mẫu trong people file. */
  org: string;
}
