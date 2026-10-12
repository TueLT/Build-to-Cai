import { describe, expect, it } from 'vitest';
import { keepIfSame, reuseItems, reuseRecord, sameData, sameJson } from './sameData';

describe('sameData', () => {
  it('so sánh sâu object/mảng JSON', () => {
    expect(sameData({ a: [1, { b: 'x' }], c: null }, { c: null, a: [1, { b: 'x' }] })).toBe(true);
    expect(sameData({ a: [1, 2] }, { a: [1, 2, 3] })).toBe(false);
    expect(sameData({ a: 1 }, { a: 1, b: undefined })).toBe(false);
    expect(sameData([], {})).toBe(false);
    expect(sameData(null, {})).toBe(false);
  });

  it('keepIfSame trả object cũ khi nội dung giống', () => {
    const before = { items: [{ id: 'a' }] };
    expect(keepIfSame(before, { items: [{ id: 'a' }] })).toBe(before);
    const next = { items: [{ id: 'b' }] };
    expect(keepIfSame(before, next)).toBe(next);
  });

  it('reuseItems giữ mảng cũ khi không đổi, giữ từng mục không đổi khi có mục mới', () => {
    const a = { id: 'a', v: 1 };
    const b = { id: 'b', v: 1 };
    const before = [a, b];
    expect(reuseItems(before, [{ id: 'a', v: 1 }, { id: 'b', v: 1 }], (item) => item.id)).toBe(before);
    const next = reuseItems(before, [{ id: 'a', v: 1 }, { id: 'b', v: 2 }, { id: 'c', v: 1 }], (item) => item.id);
    expect(next).not.toBe(before);
    expect(next[0]).toBe(a);
    expect(next[1]).toEqual({ id: 'b', v: 2 });
    const reordered = reuseItems(before, [{ id: 'b', v: 1 }, { id: 'a', v: 1 }], (item) => item.id);
    expect(reordered).toEqual([b, a]);
    expect(reordered).not.toBe(before);
  });

  it('reuseRecord giữ bản ghi cũ khi không đổi', () => {
    const run = { status: 'succeeded' };
    const before = { r1: run };
    expect(reuseRecord(before, { r1: { status: 'succeeded' } })).toBe(before);
    const next = reuseRecord(before, { r1: { status: 'succeeded' }, r2: { status: 'running' } });
    expect(next).not.toBe(before);
    expect(next.r1).toBe(run);
  });

  it('sameJson khớp với so JSON.stringify: bỏ qua trường undefined, không phụ thuộc thứ tự key', () => {
    const cases: [unknown, unknown][] = [
      [{ a: 1, b: undefined }, { a: 1 }],
      [{ a: 1, b: 2 }, { b: 2, a: 1 }],
      [{ a: [1, undefined] }, { a: [1, null] }],
      [{ a: { x: '' } }, { a: { x: '' } }],
      [{ a: 1 }, { a: '1' }],
      [{ a: [1, 2] }, { a: [2, 1] }],
      [{ a: null }, {}],
    ];
    const expected = [true, true, true, true, false, false, false];
    expect(cases.map(([a, b]) => sameJson(a, b))).toEqual(expected);
  });
});
