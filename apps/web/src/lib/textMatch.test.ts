import { describe, expect, it } from 'vitest';
import { fold, matchRanges, matchScore, queryTerms } from './textMatch';

describe('textMatch', () => {
  it('gấp chữ: bỏ dấu, đ → d, chữ thường', () => {
    expect(fold('Tổng quan Đội xe')).toBe('tong quan doi xe');
    expect(queryTerms('  bao  CÁO ')).toEqual(['bao', 'cao']);
  });

  it('mọi từ phải có mặt; khớp đầu chuỗi > đầu từ > giữa từ', () => {
    const terms = queryTerms('tong');
    expect(matchScore(queryTerms('tong quan'), 'Tổng quan')).toBeGreaterThan(0);
    expect(matchScore(queryTerms('tong xe'), 'Tổng quan')).toBe(0);
    const start = matchScore(terms, 'Tổng quan');
    const word = matchScore(terms, 'Trang tổng quan');
    const inside = matchScore(terms, 'Cộng tổng');
    expect(start).toBeGreaterThan(word);
    expect(matchScore(terms, 'Xtong')).toBeLessThan(inside);
  });

  it('đoạn khớp tính trên chuỗi gốc có dấu', () => {
    const text = 'Báo cáo tổng hợp';
    const ranges = matchRanges(text, queryTerms('bao tong'));
    expect(ranges.map(([a, b]) => text.slice(a, b))).toEqual(['Báo', 'tổng']);
  });
});
