import { describe, expect, it } from 'vitest';
import { ROLE_ACTIONS } from './roleActions';

describe('ROLE_ACTIONS', () => {
  it('có action ticket của platform (Spec 065), cấp trên org: editor không báo "Hành động quyền không hợp lệ" cho template dùng chúng', () => {
    expect(ROLE_ACTIONS['ticket.create']).toEqual(['org']);
    expect(ROLE_ACTIONS['ticket.manage']).toEqual(['org']);
  });
});
