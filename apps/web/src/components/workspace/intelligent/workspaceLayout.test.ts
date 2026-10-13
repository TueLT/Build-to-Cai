import { describe, expect, it } from 'vitest';
import type { TemplateWidgetView, WorkspaceLayoutItem } from '../../../api/client';
import { defaultLayout, matchTemplateCard, mergeLayout } from './workspaceLayout';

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
