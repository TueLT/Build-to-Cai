import { describe, expect, it } from 'vitest';
import { patchStreamingTail, splitMarkdownBlocks } from './streamingMarkdown';

describe('splitMarkdownBlocks', () => {
  it('cắt ở dòng trống, nối lại đúng chữ gốc', () => {
    const text = '# Tieu de\n\nDoan mot.\n\nDoan hai dang viet';
    const blocks = splitMarkdownBlocks(text);
    expect(blocks).toEqual(['# Tieu de\n\n', 'Doan mot.\n\n', 'Doan hai dang viet']);
    expect(blocks.join('')).toBe(text);
  });

  it('không cắt trong khối code', () => {
    const text = '```py\na = 1\n\nb = 2\n```\n\nSau code';
    expect(splitMarkdownBlocks(text)).toEqual(['```py\na = 1\n\nb = 2\n```\n\n', 'Sau code']);
  });

  it('không cắt danh sách rời hoặc nội dung thụt lề của mục', () => {
    const text = '1. Mot\n\n2. Hai\n\n   tiep muc hai\n\nKet';
    expect(splitMarkdownBlocks(text)).toEqual(['1. Mot\n\n2. Hai\n\n   tiep muc hai\n\n', 'Ket']);
  });

  it('dòng cuối chưa có chữ thì chưa cắt (có thể là mục danh sách)', () => {
    expect(splitMarkdownBlocks('1. Mot\n\n2')).toEqual(['1. Mot\n\n2']);
  });

  it('chữ kết thúc bằng dòng trống: khối cuối rỗng', () => {
    const blocks = splitMarkdownBlocks('Doan\n\n');
    expect(blocks.join('')).toBe('Doan\n\n');
    expect(blocks).toEqual(['Doan\n\n']);
  });
});

describe('patchStreamingTail', () => {
  it('đóng tạm ** đang mở, bỏ dấu mở chưa có chữ', () => {
    expect(patchStreamingTail('1. **Lap lich')).toBe('1. **Lap lich**');
    expect(patchStreamingTail('Kiem tra **')).toBe('Kiem tra');
    expect(patchStreamingTail('**Xong** roi')).toBe('**Xong** roi');
  });

  it('đóng tạm `code` và ~~ đang mở', () => {
    expect(patchStreamingTail('Chay `npm te')).toBe('Chay `npm te`');
    expect(patchStreamingTail('Bo ~~cu')).toBe('Bo ~~cu~~');
  });

  it('khối code đang mở: đóng tạm; dòng mở rào vừa gõ thì giấu', () => {
    expect(patchStreamingTail('```ts\nconst a = 1')).toBe('```ts\nconst a = 1\n```');
    expect(patchStreamingTail('Vi du:\n```t')).toBe('Vi du:');
  });

  it('giấu dòng cuối chưa có chữ (setext, gạch đầu dòng, tiêu đề trống)', () => {
    expect(patchStreamingTail('Doan van\n-')).toBe('Doan van');
    expect(patchStreamingTail('- Mot\n- ')).toBe('- Mot');
    expect(patchStreamingTail('Doan\n\n##')).toBe('Doan');
  });

  it('bảng: giấu hàng đang viết và hàng tiêu đề chưa có hàng phân cách', () => {
    expect(patchStreamingTail('Bang:\n| A | B')).toBe('Bang:');
    expect(patchStreamingTail('Bang:\n| A | B |\n')).toBe('Bang:');
    expect(patchStreamingTail('Bang:\n| A | B |\n|---|--')).toBe('Bang:');
    expect(patchStreamingTail('| A | B |\n|---|---|\n| 1 | 2')).toBe('| A | B |\n|---|---|');
    expect(patchStreamingTail('| A | B |\n|---|---|\n| 1 | 2 |\n')).toBe('| A | B |\n|---|---|\n| 1 | 2 |');
  });
});
