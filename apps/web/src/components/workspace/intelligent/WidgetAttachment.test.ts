import { beforeEach, describe, expect, it } from 'vitest';
import { isWidgetAttachment, parseWidgetDocument, pinWidgetToWorkspace } from './WidgetAttachment';

describe('thẻ widget đính kèm (tool widget_render)', () => {
  beforeEach(() => window.localStorage.clear());

  it('đọc tiêu đề từ dòng đầu của file thẻ', () => {
    expect(parseWidgetDocument('<!--cai-widget {"title":"Nghẽn ST03"}-->\n<div class="k-stat">27</div>'))
      .toEqual({ title: 'Nghẽn ST03', html: '<div class="k-stat">27</div>' });
    expect(parseWidgetDocument('<p>không có dòng đầu</p>')).toEqual({ title: '', html: '<p>không có dòng đầu</p>' });
  });

  it('chỉ nhận file .widget.html chưa xóa', () => {
    const base = { file_id: 'cf_1', kind: 'text' as const, mime_type: 'text/html', size_bytes: 10, deleted: false };
    expect(isWidgetAttachment({ ...base, name: 'nghen-st03.widget.html' })).toBe(true);
    expect(isWidgetAttachment({ ...base, name: 'dashboard.html' })).toBe(false);
    expect(isWidgetAttachment({ ...base, name: 'x.widget.html', deleted: true })).toBe(false);
  });

  it('ghim vào đầu workspace một lần, giữ bố cục đang có', () => {
    window.localStorage.setItem('cai.intelligentWorkspace.v1:u1', JSON.stringify({
      pool: [{ id: 'platform:overview', size: 's' }], widgets: [],
    }));
    pinWidgetToWorkspace('u1', { fileId: 'cf_9', title: 'Nghẽn ST03', html: '<p>x</p>' });
    pinWidgetToWorkspace('u1', { fileId: 'cf_9', title: 'Nghẽn ST03', html: '<p>x</p>' });
    const stored = JSON.parse(window.localStorage.getItem('cai.intelligentWorkspace.v1:u1')!);
    expect(stored.pool).toEqual([{ id: 'user:cf_9', size: 'm' }, { id: 'platform:overview', size: 's' }]);
    expect(stored.widgets).toHaveLength(1);
    expect(stored.widgets[0]).toMatchObject({ title: 'Nghẽn ST03', html: '<p>x</p>', status: 'ready' });
  });
});
