/**
 * Ma trận "Policy theo actor" (tab Role & quyền, Spec 069): hàm thuần cho trạng thái ô hàng Người và bản nháp sửa.
 * Cột, mức đã lưu của role và quyền agent do `GET /admin/role-connector-policy` tính ở backend (một nguồn sự thật cho
 * đơn vị connector); quyết định quyền vẫn ở backend.
 */
import type { ConnectorLevel, RoleConnectorPolicyView, UpdateRoleConnectorPolicyCommand } from '../../api/client';

/** Trạng thái ô hàng Người: `unset` = role chưa khai đơn vị (không giới hạn thêm), `blocked` = khai `none`. */
export type HumanState = 'unset' | 'blocked' | 'read' | 'write';
export const HUMAN_STATES: HumanState[] = ['unset', 'blocked', 'read', 'write'];

/** Nháp: role → đơn vị → mức mới (`null` = Chưa khai). Chỉ chứa ô khác mức đã lưu. */
export type PolicyDraft = Record<string, Record<string, ConnectorLevel | null>>;

export const stateOf = (level: ConnectorLevel | null | undefined): HumanState =>
  level == null ? 'unset' : level === 'none' ? 'blocked' : level;
export const levelOf = (state: HumanState): ConnectorLevel | null =>
  state === 'unset' ? null : state === 'blocked' ? 'none' : state;

export function savedLevel(view: RoleConnectorPolicyView, roleId: string, unit: string): ConnectorLevel | null {
  return view.roles?.find((role) => role.role_id === roleId)?.levels?.[unit] ?? null;
}

/** Mức đang hiện của ô: nháp nếu có, không thì mức đã lưu. */
export function cellLevel(view: RoleConnectorPolicyView, draft: PolicyDraft, roleId: string, unit: string): ConnectorLevel | null {
  const row = draft[roleId];
  return row && unit in row ? row[unit] : savedLevel(view, roleId, unit);
}

/** Đặt mức một ô; trùng mức đã lưu thì bỏ khỏi nháp (nháp chỉ giữ thay đổi thật). */
export function setCell(view: RoleConnectorPolicyView, draft: PolicyDraft, roleId: string, unit: string,
  level: ConnectorLevel | null): PolicyDraft {
  const row = { ...(draft[roleId] ?? {}) };
  if (level === savedLevel(view, roleId, unit)) delete row[unit];
  else row[unit] = level;
  const next = { ...draft };
  if (Object.keys(row).length) next[roleId] = row;
  else delete next[roleId];
  return next;
}

export const draftCount = (draft: PolicyDraft): number =>
  Object.values(draft).reduce((sum, row) => sum + Object.keys(row).length, 0);

export const isDirty = (draft: PolicyDraft, roleId: string, unit: string): boolean =>
  Boolean(draft[roleId] && unit in draft[roleId]);

/** Body `roles` của `PUT /admin/role-connector-policy`: đúng các ô đã đổi. */
export const draftCommand = (draft: PolicyDraft): UpdateRoleConnectorPolicyCommand['roles'] => draft;

/** Tên hiển thị của agent theo danh bạ; agent không có trong danh bạ (đã tắt, người xem không thấy) hiện bằng id. */
export function agentName(directory: readonly { agent_id: string; name: string }[], agentId: string): string {
  return directory.find((agent) => agent.agent_id === agentId)?.name || agentId;
}
