import { describe, expect, it } from 'vitest';
import { caiRoute, parseCaiLink } from './caiLinks';

describe('link cai: (Spec 083)', () => {
  it('nhận đúng ba loại và danh sách trang đóng', () => {
    expect(parseCaiLink('cai:ticket/3')).toEqual({ kind: 'ticket', number: 3 });
    expect(parseCaiLink(' cai:conversation/conv_01-A ')).toEqual({ kind: 'conversation', id: 'conv_01-A' });
    expect(parseCaiLink('cai:page/admin/roles')).toEqual({ kind: 'page', key: 'admin/roles' });
    expect(parseCaiLink('cai:page/settings/connectors')).toEqual({ kind: 'page', key: 'settings/connectors' });
  });

  it('đích lạ, sai dạng hoặc không phải cai: → null', () => {
    for (const href of ['cai:agent/a02', 'cai:page/admin/secret', 'cai:ticket/0', 'cai:ticket/abc', 'CAI:ticket/3',
      'cai:conversation/../x', 'https://example.test', 'javascript:alert(1)', '', null, undefined]) {
      expect(parseCaiLink(href)).toBeNull();
    }
  });

  it('đường dẫn trong app: tab Quản trị đi qua state', () => {
    expect(caiRoute({ kind: 'ticket', number: 12 })).toEqual({ path: '/tickets/12' });
    expect(caiRoute({ kind: 'conversation', id: 'c-1' })).toEqual({ path: '/conversations/c-1' });
    expect(caiRoute({ kind: 'page', key: 'settings/approval' })).toEqual({ path: '/settings/approval' });
    const admin = caiRoute({ kind: 'page', key: 'admin/changes' });
    expect(admin.path).toBe('/admin');
    expect(admin.state?.adminTab).toBe('changes');
    expect(typeof admin.state?.nonce).toBe('number');
  });
});
