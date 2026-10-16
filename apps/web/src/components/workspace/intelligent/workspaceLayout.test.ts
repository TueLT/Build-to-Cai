import { describe, expect, it } from 'vitest';
import type { TemplateArtifactView, WorkspaceLayoutItem } from '../../../api/client';
import { SIZE_GRID } from './widgetSpec';
import {
  applyCells, compactLayout, defaultLayout, matchTemplateCard, mergeLayout, normalizeLayout, packSizes, placeAt, placeAtTop,
  removeItem, resizeItem, sameLayout, tidyLayout, DEFAULT_PLATFORM_SIZES,
} from './workspaceLayout';

/** Bố cục lưới 12 cột (Spec 068 §1): ô `{ref, x, y, w, h}`, widget dồn lên. Cùng ví dụ với backend test_workspace_layout.py. */

const cell = (ref: string, x: number, y: number, w: number, h: number): WorkspaceLayoutItem => ({ ref, x, y, w, h });

const DEFAULT = [cell('platform:action', 0, 0, 6, 6), cell('platform:overview', 6, 0, 6, 6), cell('platform:agents', 0, 6, 12, 9)];

function card(ref: string, title: string, extra: Partial<TemplateArtifactView> = {}): TemplateArtifactView {
  return {
    ref, artifact_key: ref.split(':')[1], title, description: '', default_size: 'm', default_in_workspace: false,
    revision: 'sha', html_sha256: 'sha', size_bytes: 10, ...extra,
  };
}

describe('lưới và dồn lên', () => {
  it('bảng cỡ khởi đầu khớp backend (SIZE_GRID)', () => {
    expect(SIZE_GRID).toEqual({ s: { w: 4, h: 6 }, m: { w: 6, h: 6 }, l: { w: 12, h: 9 } });
  });

  it('dồn lên chỗ trống phía trên; chồng nhau thì mục sau xuống dưới; kết quả theo hàng rồi cột', () => {
    expect(compactLayout([cell('a', 0, 0, 6, 3), cell('b', 6, 9, 6, 2), cell('c', 3, 1, 6, 2), cell('d', 0, 10, 2, 1)]))
      .toEqual([cell('a', 0, 0, 6, 3), cell('d', 0, 3, 2, 1), cell('c', 3, 3, 6, 2), cell('b', 6, 5, 6, 2)]);
  });

  it('kẹp ô ngoài lưới và bỏ mục trùng ref khi đọc', () => {
    expect(normalizeLayout([cell('user:a', 10, 7, 6, 40), cell('user:b', 0, 30, 4, 0), cell('user:a', 0, 0, 2, 2)]))
      .toEqual([cell('user:b', 0, 0, 4, 1), cell('user:a', 6, 0, 6, 24)]);
  });

  it('bố cục mặc định: platform rồi thẻ của tổ chức khai default_in_workspace, xếp theo thứ tự như backend', () => {
    expect(packSizes(DEFAULT_PLATFORM_SIZES)).toEqual(DEFAULT);
    expect(defaultLayout([card('template:a', 'A dài đủ', { default_in_workspace: true, default_size: 's' }),
      card('template:b', 'B dài đủ')])).toEqual([...DEFAULT, cell('template:a', 0, 15, 4, 6)]);
  });

  it('cùng bố cục khi chỉ khác thứ tự trong mảng; khác ô thì khác', () => {
    expect(sameLayout(DEFAULT, [...DEFAULT].reverse())).toBe(true);
    expect(sameLayout(DEFAULT, [cell('platform:action', 0, 0, 4, 6), ...DEFAULT.slice(1)])).toBe(false);
  });
});

describe('thêm, thả, ẩn, đổi cỡ', () => {
  it('thêm: góc trên bên trái với cỡ khởi đầu, widget khác dời xuống rồi dồn lên (như backend pin_to_top)', () => {
    expect(placeAtTop(DEFAULT, 'user:wg_1', 'm')).toEqual([
      cell('user:wg_1', 0, 0, 6, 6), cell('platform:overview', 6, 0, 6, 6), cell('platform:action', 0, 6, 6, 6),
      cell('platform:agents', 0, 12, 12, 9)]);
    expect(placeAtTop(DEFAULT, 'platform:action', 'l')).toBe(DEFAULT);
  });

  it('thả từ thư viện vào một ô: widget mới giữ ô đó, widget đang ở đó bị đẩy xuống', () => {
    expect(placeAt(DEFAULT, 'template:x', { x: 6, y: 0, w: 4, h: 6 })).toEqual([
      cell('platform:action', 0, 0, 6, 6), cell('template:x', 6, 0, 4, 6), cell('platform:overview', 6, 6, 6, 6),
      cell('platform:agents', 0, 12, 12, 9)]);
  });

  it('ẩn: widget bên dưới dồn lên', () => {
    expect(removeItem([cell('a', 0, 0, 6, 6), cell('b', 0, 6, 6, 3), cell('c', 6, 0, 6, 2)], 'a'))
      .toEqual([cell('b', 0, 0, 6, 3), cell('c', 6, 0, 6, 2)]);
  });

  it('cỡ nhanh: ô theo SIZE_GRID, giữ hàng của widget, kéo vào trong lưới; widget vướng dời xuống', () => {
    expect(resizeItem(DEFAULT, 'platform:overview', 'l')).toEqual([
      cell('platform:overview', 0, 0, 12, 9), cell('platform:action', 0, 9, 6, 6), cell('platform:agents', 0, 15, 12, 9)]);
    expect(resizeItem(DEFAULT, 'platform:agents', 's')).toEqual([...DEFAULT.slice(0, 2), cell('platform:agents', 0, 6, 4, 6)]);
  });

  it('áp ô sau khi kéo trên lưới; mục không vẽ trên lưới vẫn giữ (không mất khi lưu)', () => {
    expect(applyCells([cell('a', 0, 0, 6, 6), cell('hidden', 6, 0, 6, 6)], [cell('a', 6, 0, 6, 6)]))
      .toEqual([cell('a', 6, 0, 6, 6), cell('hidden', 6, 6, 6, 6)]);
  });
});

describe('gộp bố cục khi hai tab cùng sửa (409)', () => {
  it('giữ widget tab kia vừa ghim (góc trên trái) và đổi cỡ của tab này; mục tab này không đổi lấy ô của server', () => {
    const server = placeAtTop(DEFAULT, 'user:wg_a', 'm');
    const local = resizeItem(DEFAULT, 'platform:agents', 's');
    expect(mergeLayout(DEFAULT, local, server)).toEqual([
      cell('user:wg_a', 0, 0, 6, 6), cell('platform:overview', 6, 0, 6, 6), cell('platform:action', 0, 6, 6, 6),
      cell('platform:agents', 0, 12, 4, 6)]);
  });

  it('mục tab kia đã gỡ thì gỡ; mục tab này vừa thêm thì giữ; ô tab kia đổi (tab này không đổi) thì lấy của tab kia', () => {
    const server = [cell('platform:action', 0, 0, 12, 3), cell('platform:agents', 0, 3, 12, 9)];
    const local = [cell('template:x', 0, 15, 4, 6), ...DEFAULT];
    expect(mergeLayout(DEFAULT, local, server)).toEqual([
      cell('platform:action', 0, 0, 12, 3), cell('platform:agents', 0, 3, 12, 9), cell('template:x', 0, 12, 4, 6)]);
  });

  it('mục tab này đã ẩn không quay lại dù server còn', () => {
    const local = removeItem(DEFAULT, 'platform:overview');
    expect(mergeLayout(DEFAULT, local, DEFAULT).map((entry) => entry.ref)).toEqual(['platform:action', 'platform:agents']);
  });
});

describe('Sắp xếp gọn (tidyLayout)', () => {
  const templates = [
    { ref: 'template:todo', title: 'Việc cần làm', default_size: 'm', default_in_workspace: false },
    { ref: 'template:st03', title: 'Nghẽn ST03', default_size: 'm', default_in_workspace: false },
  ] as unknown as Parameters<typeof tidyLayout>[1];

  it('giữ mọi widget đang hiện, xếp platform → tổ chức → cá nhân, cỡ về mặc định, hàng kín rồi dồn lên', () => {
    const current = [
      cell('user:wg_b', 0, 0, 12, 4), cell('platform:agents', 0, 4, 3, 2), cell('template:st03', 3, 4, 2, 2),
      cell('user:wg_a', 5, 4, 7, 8), cell('platform:action', 0, 12, 12, 2), cell('user:la', 0, 14, 5, 3),
    ];
    const tidy = tidyLayout(current, templates);
    expect(tidy.map((item) => item.ref).sort()).toEqual(current.map((item) => item.ref).sort());
    expect(tidy).toEqual([
      cell('platform:action', 0, 0, 6, 6), cell('template:st03', 6, 0, 6, 6),
      cell('platform:agents', 0, 6, 12, 9),
      cell('user:wg_b', 0, 15, 6, 6), cell('user:wg_a', 6, 15, 6, 6),
      cell('user:la', 0, 21, 6, 6),
    ]);
  });

  it('không thêm lại widget đã ẩn; mục lạ giữ cỡ đang có', () => {
    expect(tidyLayout([cell('user:wg_a', 4, 3, 12, 9)], templates)).toEqual([cell('user:wg_a', 0, 0, 6, 6)]);
    expect(tidyLayout([cell('khac:x', 2, 5, 3, 2)], templates)).toEqual([cell('khac:x', 0, 0, 3, 2)]);
  });
});

describe('thẻ của tổ chức theo prompt (Q7)', () => {
  const cards = [card('template:viec', 'Việc cần làm trước giao ca'), card('template:viec-ngan', 'Việc cần làm'),
    card('template:x', 'Ab')];

  it('prompt chứa trọn tiêu đề (bỏ dấu, không phân biệt hoa thường) → thẻ cụ thể nhất', () => {
    expect(matchTemplateCard('Tạo todo list việc cần làm trước giao ca', cards)?.ref).toBe('template:viec');
    expect(matchTemplateCard('viec can lam hom nay', cards)?.ref).toBe('template:viec-ngan');
  });

  it('không khớp tiêu đề hoặc tiêu đề quá ngắn → nhờ agent dựng', () => {
    expect(matchTemplateCard('Trạm sạc nào đang nghẽn?', cards)).toBeNull();
    expect(matchTemplateCard('ab', cards)).toBeNull();
  });
});
