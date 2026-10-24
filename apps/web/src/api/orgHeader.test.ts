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

  it('org của riêng một request (đọc trước lúc tải trang) thắng org đang chọn; null là org gốc', () => {
    setCurrentOrg('org-space');
    expect(identityHeaders('user-a', 'org-other')).toEqual({ 'X-Dev-User': 'user-a', 'X-CAI-Org': 'org-other' });
    expect(identityHeaders('user-a', null)).toEqual({ 'X-Dev-User': 'user-a' });
  });
});
