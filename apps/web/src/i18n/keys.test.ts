import { describe, expect, it } from 'vitest';
import { vi as viLocale } from './locales/vi';

/**
 * Key i18n viết cứng trong code (`t('a.b')`, `i18nKey="a.b"`) phải có trong bản tiếng Việt; thiếu thì i18next hiện
 * chính key thô cho người dùng (vd `connections.warning`, review UI/UX 06/10). Key dựng động (template string) không
 * kiểm được ở đây.
 */
const SOURCES = import.meta.glob(['../**/*.{ts,tsx}', '!../**/*.test.{ts,tsx}', '!../test/**', '!../api/schema.d.ts'],
  { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
const KEY_CALL = /(?:\bt\(\s*|i18nKey=\{?\s*)(['"])([A-Za-z][\w-]*(?:\.[\w-]+)+)\1/g;

function leafKeys(value: unknown, prefix = ''): string[] {
  if (typeof value === 'string') return [prefix];
  return Object.entries(value as Record<string, unknown>).flatMap(([key, child]) =>
    leafKeys(child, prefix ? `${prefix}.${key}` : key));
}

describe('key i18n trong code', () => {
  it('mọi key viết cứng đều có trong locale vi', () => {
    const leaves = new Set(leafKeys(viLocale));
    const known = (key: string) => leaves.has(key) || leaves.has(`${key}_one`) || leaves.has(`${key}_other`)
      // `t(key, { returnObjects: true })` đọc cả nhánh.
      || [...leaves].some((leaf) => leaf.startsWith(`${key}.`));
    const missing = Object.entries(SOURCES).flatMap(([file, source]) =>
      [...source.matchAll(KEY_CALL)].map((match) => match[2]).filter((key) => !known(key)).map((key) => `${file}: ${key}`));
    expect(Object.keys(SOURCES).length).toBeGreaterThan(20);
    expect(missing).toEqual([]);
  });
});
