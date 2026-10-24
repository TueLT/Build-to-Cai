import { afterEach, describe, expect, it } from 'vitest';
import i18n from './index';

// Spec 140 D16 (E5): `t(key)` không tham số được ghi nhớ; bản dịch đổi hay lời gọi có tham số thì không dùng bản nhớ.
describe('t ghi nhớ lời gọi không tham số', () => {
  afterEach(() => {
    i18n.removeResourceBundle('vi', 'memoTest');
  });

  it('bản dịch nạp thêm thay chuỗi cũ', () => {
    i18n.addResource('vi', 'memoTest', 'label', 'một');
    const t = i18n.getFixedT('vi', 'memoTest');
    expect(t('label')).toBe('một');
    expect(t('label')).toBe('một');
    i18n.addResource('vi', 'memoTest', 'label', 'hai');
    expect(t('label')).toBe('hai');
  });

  it('lời gọi có tham số không dùng bản nhớ', () => {
    i18n.addResource('vi', 'memoTest', 'greet', 'Chào {{name}}');
    const t = i18n.getFixedT('vi', 'memoTest');
    expect(t('greet', { name: 'An' })).toBe('Chào An');
    expect(t('greet', { name: 'Bình' })).toBe('Chào Bình');
    expect(t('greet')).toBe('Chào {{name}}');
    expect(t('greet', { name: 'Chi' })).toBe('Chào Chi');
  });

  it('mỗi ngôn ngữ và keyPrefix một bản nhớ', () => {
    i18n.addResources('vi', 'memoTest', { 'a.label': 'nhãn' });
    i18n.addResources('en', 'memoTest', { 'a.label': 'label' });
    expect(i18n.getFixedT('vi', 'memoTest')('a.label')).toBe('nhãn');
    expect(i18n.getFixedT('en', 'memoTest')('a.label')).toBe('label');
    expect(i18n.getFixedT('vi', 'memoTest', 'a')('label')).toBe('nhãn');
    i18n.removeResourceBundle('en', 'memoTest');
  });
});
