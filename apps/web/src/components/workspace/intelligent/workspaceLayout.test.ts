import { describe, expect, it } from 'vitest';
import type { TemplateWidgetView, WorkspaceLayoutItem } from '../../../api/client';
import { defaultLayout, matchTemplateCard, mergeLayout, tidyLayout } from './workspaceLayout';

const item = (ref: string, size: WorkspaceLayoutItem['size'] = 'm'): WorkspaceLayoutItem => ({ ref, size });

function card(ref: string, title: string, extra: Partial<TemplateWidgetView> = {}): TemplateWidgetView {
  return {
    ref, widget_key: ref.split(':')[1], title, description: '', default_size: 'm', default_in_workspace: false,
    revision: 'sha', html_sha256: 'sha', size_bytes: 10, ...extra,
  };
}

describe('gộp bố cục khi hai tab cùng sửa (409)', () => {
  const base = [item('platform:action'), item('platform:overview'), item('platform:agents', 'l')];

  it('giữ widget tab kia vừa thêm (đúng vị trí) và thay đổi của tab này', () => {
    const server = [item('user:wg_a'), ...base];
    const local = [item('platform:overview'), item('platform:action'), item('platform:agents', 's')];
    expect(mergeLayout(base, local, server)).toEqual([
      item('user:wg_a'), item('platform:overview'), item('platform:action'), item('platform:agents', 's'),
    ]);
  });

  it('mục tab kia đã gỡ thì gỡ; mục tab này vừa thêm thì giữ; cỡ tab kia đổi thì lấy của tab kia', () => {
    const server = [item('platform:action', 'l'), item('platform:agents', 'l')];
    const local = [item('template:x'), ...base];
    expect(mergeLayout(base, local, server)).toEqual([
      item('template:x'), item('platform:action', 'l'), item('platform:agents', 'l'),
    ]);
  });

  it('mục tab này đã ẩn không quay lại dù server còn', () => {
    const local = base.filter((entry) => entry.ref !== 'platform:overview');
    expect(mergeLayout(base, local, base).map((entry) => entry.ref)).toEqual(['platform:action', 'platform:agents']);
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

it('bố cục mặc định: platform + thẻ của tổ chức khai default_in_workspace', () => {
  expect(defaultLayout([card('template:a', 'A dài đủ', { default_in_workspace: true, default_size: 's' }),
    card('template:b', 'B dài đủ')])).toEqual([
    item('platform:action'), item('platform:overview'), item('platform:agents', 'l'), item('template:a', 's'),
  ]);
});

describe('Sắp xếp gọn (tidyLayout)', () => {
  const templates = [
    { ref: 'template:todo', title: 'Việc cần làm', default_size: 'm', default_in_workspace: false },
    { ref: 'template:st03', title: 'Nghẽn ST03', default_size: 'm', default_in_workspace: false },
  ] as unknown as Parameters<typeof tidyLayout>[1];

  it('giữ mọi widget đang hiện, xếp platform → tổ chức → cá nhân, cỡ về mặc định, hàng kín', () => {
    const current = [
      { ref: 'user:wg_b', size: 'l' }, { ref: 'platform:agents', size: 's' }, { ref: 'template:st03', size: 's' },
      { ref: 'user:wg_a', size: 's' }, { ref: 'platform:action', size: 'l' },
    ] as const;
    const tidy = tidyLayout([...current], templates);
    expect(tidy.map((item) => item.ref).sort()).toEqual(current.map((item) => item.ref).sort());
    expect(tidy).toEqual([
      { ref: 'platform:action', size: 'm' }, { ref: 'template:st03', size: 'm' },
      { ref: 'platform:agents', size: 'l' },
      { ref: 'user:wg_b', size: 'm' }, { ref: 'user:wg_a', size: 'm' },
    ]);
  });

  it('không thêm lại widget đã ẩn', () => {
    expect(tidyLayout([{ ref: 'user:wg_a', size: 'l' }], templates)).toEqual([{ ref: 'user:wg_a', size: 'm' }]);
  });
});
