import { describe, expect, it } from 'vitest';
import type { RoleConnectorPolicyView } from '../../api/client';
import { agentName, cellLevel, draftCount, isDirty, levelOf, setCell, stateOf } from './policyMatrixModel';

/** Ma trận tổng hợp theo contract `GET /admin/role-connector-policy`; không phải dữ liệu thật. */
const VIEW: RoleConnectorPolicyView = {
  org_id: 'org-sample', template_version: 3, can_manage: true,
  columns: [{ key: 'google:calendar', label: 'Google Calendar', kind: 'google', product: 'calendar', tool_ids: ['calendar_list_events'] }],
  roles: [
    { role_id: 'ke-toan', title: 'Kế toán viên', levels: { 'google:calendar': 'read' } },
    { role_id: 'truong-phong', title: 'Trưởng phòng', levels: {} },
  ],
  agents: [],
};

describe('policyMatrixModel', () => {
  it('stateOf / levelOf: none ↔ Chặn, không khai ↔ Chưa khai', () => {
    expect([null, 'none', 'read', 'write'].map((level) => stateOf(level as never))).toEqual(['unset', 'blocked', 'read', 'write']);
    expect(['unset', 'blocked', 'read', 'write'].map((state) => levelOf(state as never))).toEqual([null, 'none', 'read', 'write']);
  });

  it('setCell: ghi vào nháp; đặt lại đúng mức đã lưu thì bỏ khỏi nháp', () => {
    let draft = setCell(VIEW, {}, 'ke-toan', 'google:calendar', 'write');
    expect(cellLevel(VIEW, draft, 'ke-toan', 'google:calendar')).toBe('write');
    expect(isDirty(draft, 'ke-toan', 'google:calendar')).toBe(true);
    draft = setCell(VIEW, draft, 'ke-toan', 'google:calendar', 'read');
    expect(draft).toEqual({});
    expect(draftCount(draft)).toBe(0);
  });

  it('setCell: Chưa khai là null trong nháp (xóa khóa khi lưu); ô chưa khai đặt lại Chưa khai thì không đổi', () => {
    const draft = setCell(VIEW, {}, 'ke-toan', 'google:calendar', null);
    expect(draft).toEqual({ 'ke-toan': { 'google:calendar': null } });
    expect(cellLevel(VIEW, draft, 'ke-toan', 'google:calendar')).toBeNull();
    expect(setCell(VIEW, {}, 'truong-phong', 'google:calendar', null)).toEqual({});
    expect(draftCount(setCell(VIEW, draft, 'truong-phong', 'google:calendar', 'none'))).toBe(2);
  });

  it('agentName: theo danh bạ, không có thì id', () => {
    expect(agentName([{ agent_id: 'a', name: 'Trợ lý' }], 'a')).toBe('Trợ lý');
    expect(agentName([], 'b')).toBe('b');
  });
});
