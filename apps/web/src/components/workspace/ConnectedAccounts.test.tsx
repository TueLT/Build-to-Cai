import { describe, expect, it } from 'vitest';
import type { ConnectedAccountView } from '../../api/client';
import { accountName } from './ConnectedAccounts';

const account = (label: string, isDefault: boolean) => ({
  account_id: `${label.length}`.padEnd(16, 'a'), label, default: isDefault, status: 'connected', health: 'ok',
  problems: [], missing_scopes: [], legacy: false,
}) as ConnectedAccountView;

describe('accountName', () => {
  it('email trước (Google); không có email thì nhãn của tài khoản mặc định (Meta: tên doanh nghiệp), rồi tài khoản đầu', () => {
    expect(accountName({ email: 'agent@example.test', accounts: [account('Hoa Mai Shop', true)] })).toBe('agent@example.test');
    expect(accountName({ email: null, accounts: [account('Trần Minh Anh', false), account('Hoa Mai Shop', true)] }))
      .toBe('Hoa Mai Shop');
    expect(accountName({ email: null, accounts: [account('Trần Minh Anh', false)] })).toBe('Trần Minh Anh');
    expect(accountName({ email: null, accounts: [] })).toBeNull();
    expect(accountName(undefined)).toBeNull();
  });
});
