import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { errorResponse, jsonResponse, stubFetch } from '../../../test/apiStub';
import { WidgetAttachment, isWidgetAttachment, parseWidgetDocument } from './WidgetAttachment';
import { renderWithToaster } from '../../../test/renderWithToaster';

const ATTACHMENT = {
  file_id: 'cf_9', name: 'don-tre.widget.html', kind: 'text' as const, mime_type: 'text/html', size_bytes: 10, deleted: false,
};

describe('thẻ widget đính kèm (tool widget_render)', () => {
  it('đọc tiêu đề từ dòng đầu của file thẻ', () => {
    expect(parseWidgetDocument('<!--cai-widget {"title":"Đơn trễ"}-->\n<div class="k-stat">27</div>'))
      .toEqual({ title: 'Đơn trễ', html: '<div class="k-stat">27</div>' });
    expect(parseWidgetDocument('<p>không có dòng đầu</p>')).toEqual({ title: '', html: '<p>không có dòng đầu</p>' });
  });

  it('chỉ nhận file .widget.html chưa xóa', () => {
    const base = { file_id: 'cf_1', kind: 'text' as const, mime_type: 'text/html', size_bytes: 10, deleted: false };
    expect(isWidgetAttachment({ ...base, name: 'don-tre.widget.html' })).toBe(true);
    expect(isWidgetAttachment({ ...base, name: 'dashboard.html' })).toBe(false);
    expect(isWidgetAttachment({ ...base, name: 'x.widget.html', deleted: true })).toBe(false);
  });

  it('Ghim: server lưu thẻ từ file_id (không gửi HTML, không dùng localStorage)', async () => {
    const stub = stubFetch((url, init) => {
      if (url.includes('/files/cf_9/content')) {
        return new Response('<!--cai-widget {"title":"Đơn trễ"}-->\n<p>12</p>', { headers: { 'content-type': 'text/html' } });
      }
      if (url.endsWith('/me/workspace/widgets') && init?.method === 'POST') return jsonResponse({ widget: {}, layout: {} }, 201);
      return undefined;
    });
    renderWithToaster(<WidgetAttachment attachment={ATTACHMENT} devUser="user-a" fallback={<p>fallback</p>} />);
    const pin = await screen.findByRole('button', { name: /Ghim vào workspace/ });
    await waitFor(() => expect(pin).toBeEnabled());
    fireEvent.click(pin);
    await screen.findByRole('button', { name: /Đã ghim/ });
    expect(stub.callsTo('/me/workspace/widgets')[0].body).toEqual({ file_id: 'cf_9', add_to_layout: true });
    expect(window.localStorage.length).toBe(0);
  });

  it('Ghim lỗi: báo câu lỗi riêng của workspace, cho ghim lại', async () => {
    stubFetch((url, init) => {
      if (url.includes('/files/cf_9/content')) return new Response('<p>12</p>');
      if (url.endsWith('/me/workspace/widgets') && init?.method === 'POST') {
        return errorResponse(422, 'widget_html_invalid', 'gặp fetch');
      }
      return undefined;
    });
    renderWithToaster(<WidgetAttachment attachment={ATTACHMENT} devUser="user-a" fallback={<p>fallback</p>} />);
    const pin = await screen.findByRole('button', { name: /Ghim vào workspace/ });
    await waitFor(() => expect(pin).toBeEnabled());
    fireEvent.click(pin);
    expect(await screen.findByRole('alert')).toHaveTextContent('không ghim được'); // toast đỏ
    expect(screen.getByRole('button', { name: /Ghim vào workspace/ })).toBeEnabled();
  });
});
