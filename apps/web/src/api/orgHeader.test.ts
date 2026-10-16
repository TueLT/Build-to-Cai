import { afterEach, describe, expect, it } from 'vitest';
import { identityHeaders, setSessionAuth, setCurrentOrg } from './client';

describe('header org đang chọn (Spec 087 §7)', () => {
  afterEach(() => {
    setCurrentOrg(null);
    setSessionAuth('dev');
  });

  it('chưa chọn org thì không gửi X-CAI-Org; chọn rồi thì gửi kèm cả khi đăng nhập Google', () => {
    expect(identityHeaders('user-a')).toEqual({ 'X-Dev-User': 'user-a' });
    setCurrentOrg('org-space');
    expect(identityHeaders('user-a')).toEqual({ 'X-Dev-User': 'user-a', 'X-CAI-Org': 'org-space' });
    setSessionAuth('google');
    expect(identityHeaders('user-a')).toEqual({ 'X-CAI-Org': 'org-space' });
  });
});
