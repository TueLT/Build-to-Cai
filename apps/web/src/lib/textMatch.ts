/**
 * Khớp chữ không dấu cho bảng lệnh và tìm kiếm (Spec 140 D4): "tong quan" khớp "Tổng quan", "đ" khớp "d", không phân
 * biệt hoa thường. Cùng cách gấp chữ với `cai_search_text(lower(...))` của server (unaccent), để kết quả trên máy và kết
 * quả tìm tin nhắn của server giống nhau.
 */

/** Gấp một chuỗi: bỏ dấu (NFD, bỏ dấu kết hợp), đ → d, chữ thường. */
export function fold(text: string): string {
  return text.normalize('NFD').replace(/\p{M}/gu, '').replace(/đ/g, 'd').replace(/Đ/g, 'D').toLowerCase();
}

/** Từ khóa của câu tìm: gấp rồi tách theo khoảng trắng, bỏ rỗng. */
export function queryTerms(query: string): string[] {
  return fold(query).split(/\s+/).filter(Boolean);
}

/**
 * Điểm khớp của `text` với các từ khóa: mọi từ phải có mặt (AND), không có thì `0`. Điểm cao hơn khi khớp từ đầu chuỗi,
 * rồi đầu một từ, rồi giữa từ; chuỗi ngắn hơn thắng khi bằng điểm (gần đúng tên hơn).
 */
export function matchScore(terms: string[], text: string): number {
  if (terms.length === 0) return 1;
  const folded = fold(text);
  let score = 0;
  for (const term of terms) {
    const index = folded.indexOf(term);
    if (index < 0) return 0;
    if (index === 0) score += 3;
    else if (/[\s\-_/.:([]/.test(folded[index - 1] ?? '')) score += 2;
    else score += 1;
  }
  return score + 1 / (1 + folded.length);
}

/**
 * Các đoạn `[start, end)` trong chuỗi gốc khớp từ khóa (để in đậm). Gấp từng ký tự gốc nên vị trí đúng cả khi một ký tự
 * gốc thành nhiều ký tự (hiếm) hay chữ có dấu tổ hợp.
 */
export function matchRanges(text: string, terms: string[]): Array<[number, number]> {
  if (terms.length === 0 || !text) return [];
  // folded[i] thuộc ký tự gốc owner[i].
  let folded = '';
  const owner: number[] = [];
  const chars = Array.from(text);
  const starts: number[] = [];
  let offset = 0;
  chars.forEach((char, index) => {
    starts.push(offset);
    offset += char.length;
    const piece = fold(char);
    folded += piece;
    for (let k = 0; k < piece.length; k += 1) owner.push(index);
  });
  starts.push(offset);
  const ranges: Array<[number, number]> = [];
  for (const term of terms) {
    let from = 0;
    for (;;) {
      const index = folded.indexOf(term, from);
      if (index < 0) break;
      const first = owner[index];
      const last = owner[index + term.length - 1];
      if (first !== undefined && last !== undefined) ranges.push([starts[first], starts[last + 1]]);
      from = index + term.length;
    }
  }
  ranges.sort((a, b) => a[0] - b[0]);
  const merged: Array<[number, number]> = [];
  for (const range of ranges) {
    const previous = merged[merged.length - 1];
    if (previous && range[0] <= previous[1]) previous[1] = Math.max(previous[1], range[1]);
    else merged.push([...range]);
  }
  return merged;
}
