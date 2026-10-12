import { describe, expect, it } from 'vitest';
import { maxOf, minOf } from './numbers';

describe('maxOf / minOf', () => {
  it('giống Math.max/Math.min với spread, kể cả mảng rỗng, ngưỡng và NaN', () => {
    expect(maxOf([3, 9, 1])).toBe(9);
    expect(maxOf([], 1)).toBe(1);
    expect(maxOf([0.5], 1)).toBe(1);
    expect(maxOf([])).toBe(-Infinity);
    expect(minOf([3, 9, 1])).toBe(1);
    expect(Number.isNaN(minOf([1, NaN]))).toBe(true);
  });

  it('chạy được với mảng rất dài (spread vượt giới hạn tham số)', () => {
    const values = Array.from({ length: 500_000 }, (_, index) => index);
    expect(maxOf(values)).toBe(499_999);
    expect(minOf(values)).toBe(0);
  });
});
