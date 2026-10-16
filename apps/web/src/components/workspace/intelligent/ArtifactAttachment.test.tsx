import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { errorResponse, jsonResponse, stubFetch } from '../../../test/apiStub';
import { ArtifactAttachment, isArtifactAttachment, parseArtifactDocument } from './ArtifactAttachment';
import { dataStamp } from './useArtifactData';
import { buildCardDocument } from './HtmlCard';
import { renderWithToaster } from '../../../test/renderWithToaster';

const ATTACHMENT = {
  file_id: 'cf_9', name: 'don-tre.artifact.html', kind: 'text' as const, mime_type: 'text/html', size_bytes: 10, deleted: false,
};

describe('artifact đính kèm (tool artifact_render)', () => {
  it('đọc tiêu đề từ dòng đầu của file thẻ', () => {
    expect(parseArtifactDocument('<!--cai-artifact {"title":"Đơn trễ"}-->\n<div class="k-stat">27</div>'))
      .toEqual({ title: 'Đơn trễ', html: '<div class="k-stat">27</div>' });
    expect(parseArtifactDocument('<p>không có dòng đầu</p>')).toEqual({ title: '', html: '<p>không có dòng đầu</p>' });
    // Spec 084: byte của file dựng trước khi đổi tên giữ dòng đầu cũ (`widget_key` → artifactKey).
    expect(parseArtifactDocument('<!--cai-widget {"title":"Cũ","widget_key":"dashboard-doi-xe"}-->\n<p>1</p>'))
      .toEqual({ title: 'Cũ', html: '<p>1</p>', artifactKey: 'dashboard-doi-xe' });
  });

  it('chỉ nhận file .artifact.html chưa xóa', () => {
    const base = { file_id: 'cf_1', kind: 'text' as const, mime_type: 'text/html', size_bytes: 10, deleted: false };
    expect(isArtifactAttachment({ ...base, name: 'don-tre.artifact.html' })).toBe(true);
    expect(isArtifactAttachment({ ...base, name: 'dashboard.html' })).toBe(false);
    expect(isArtifactAttachment({ ...base, name: 'x.artifact.html', deleted: true })).toBe(false);
    // Spec 084: migration 0069 đã đổi tên file cũ; đuôi `.widget.html` không còn là artifact.
    expect(isArtifactAttachment({ ...base, name: 'don-tre.widget.html' })).toBe(false);
  });

  it('Ghim: server lưu thẻ từ file_id (không gửi HTML, không dùng localStorage)', async () => {
    const stub = stubFetch((url, init) => {
      if (url.includes('/files/cf_9/content')) {
        return new Response('<!--cai-artifact {"title":"Đơn trễ"}-->\n<p>12</p>', { headers: { 'content-type': 'text/html' } });
      }
      if (url.endsWith('/me/artifacts') && init?.method === 'POST') return jsonResponse({ artifact: {}, layout: {} }, 201);
      return undefined;
    });
    renderWithToaster(<ArtifactAttachment attachment={ATTACHMENT} devUser="user-a" fallback={<p>fallback</p>} />);
    const pin = await screen.findByRole('button', { name: /Ghim vào workspace/ });
    await waitFor(() => expect(pin).toBeEnabled());
    fireEvent.click(pin);
    await screen.findByRole('button', { name: /Đã ghim/ });
    expect(stub.callsTo('/me/artifacts')[0].body).toEqual({ file_id: 'cf_9', add_to_layout: true });
    expect(window.localStorage.length).toBe(0);
  });

  it('Ghim lỗi: báo câu lỗi riêng của workspace, cho ghim lại', async () => {
    stubFetch((url, init) => {
      if (url.includes('/files/cf_9/content')) return new Response('<p>12</p>');
      if (url.endsWith('/me/artifacts') && init?.method === 'POST') {
        return errorResponse(422, 'artifact_html_invalid', 'gặp fetch');
      }
      return undefined;
    });
    renderWithToaster(<ArtifactAttachment attachment={ATTACHMENT} devUser="user-a" fallback={<p>fallback</p>} />);
    const pin = await screen.findByRole('button', { name: /Ghim vào workspace/ });
    await waitFor(() => expect(pin).toBeEnabled());
    fireEvent.click(pin);
    expect(await screen.findByRole('alert')).toHaveTextContent('không ghim được'); // toast đỏ
    expect(screen.getByRole('button', { name: /Ghim vào workspace/ })).toBeEnabled();
  });
});

describe('artifact đính kèm có số liệu và nút giao việc (Spec 068 §7)', () => {
  const AS_OF = '2026-10-14T01:00:00+00:00';
  const SOURCES = [{ key: 'readiness', agent_id: 'gsm-tinh-trang-xe', tool_id: 'fleet_get_readiness', args: {} }];
  const CARD_FILE = `<!--cai-artifact ${JSON.stringify({ title: 'Sẵn sàng', sources: SOURCES,
    data: { readiness: { so_xe_san_sang: 291, tong_xe: 400 } }, data_as_of: AS_OF })}-->\n<div id="n"></div>`;

  it('đọc số đầu và mốc từ dòng đầu; thẻ không có số giữ nguyên dạng cũ', () => {
    expect(parseArtifactDocument(CARD_FILE)).toEqual({
      title: 'Sẵn sàng', html: '<div id="n"></div>',
      data: { values: { readiness: { so_xe_san_sang: 291, tong_xe: 400 } }, dataAsOf: AS_OF, errors: [] } });
    expect(parseArtifactDocument('<!--cai-artifact {"title":"A","data":{},"data_as_of":"x"}-->\n<p/>')).toEqual({ title: 'A', html: '<p/>' });
    expect(parseArtifactDocument('<!--cai-artifact {"title":"A","data":[1]}-->\n<p/>')).toEqual({ title: 'A', html: '<p/>' });
  });

  it('hiện số đầu cho thẻ (caiCard.data) kèm mốc ngắn "HH:MM DD/MM" ở header; không có nút Làm mới', async () => {
    stubFetch((url) => (url.includes('/files/cf_9/content') ? new Response(CARD_FILE, { headers: { 'content-type': 'text/html' } }) : undefined));
    const { container } = renderWithToaster(<ArtifactAttachment attachment={ATTACHMENT} devUser="user-a" fallback={<p>fallback</p>} />);
    const stamp = dataStamp(AS_OF)!;
    const asOf = await screen.findByTestId('data-as-of');
    expect(asOf).toHaveTextContent(`${stamp.time} ${stamp.date}`);
    expect(asOf).toHaveAttribute('title', `Số liệu lúc ${stamp.time} ngày ${stamp.date}`);
    const doc = container.querySelector('iframe')!.getAttribute('srcdoc')!;
    expect(doc).toContain('"so_xe_san_sang":291');
    expect(doc).toContain(`dataAsOf:"${AS_OF}"`);
    expect(screen.queryByRole('button', { name: /Làm mới/ })).toBeNull();  // ghim vào workspace để làm mới
    expect(screen.getByRole('button', { name: /Ghim vào workspace/ })).toBeInTheDocument();
  });

  it('thẻ không có số liệu: không có dòng "Số liệu lúc"', async () => {
    stubFetch((url) => (url.includes('/files/cf_9/content') ? new Response('<!--cai-artifact {"title":"Đơn trễ"}-->\n<p>12</p>') : undefined));
    const { container } = renderWithToaster(<ArtifactAttachment attachment={ATTACHMENT} devUser="user-a" fallback={<p>fallback</p>} />);
    await waitFor(() => expect(container.querySelector('iframe')).not.toBeNull());
    expect(screen.queryByTestId('data-as-of')).toBeNull();
  });

  it('nút data-cai-action trong thẻ gọi onAction (giao việc trong hội thoại); chỉ nhận tin từ đúng khung và nonce', async () => {
    stubFetch((url) => (url.includes('/files/cf_9/content') ? new Response(CARD_FILE) : undefined));
    const onAction = vi.fn();
    const { container } = renderWithToaster(
      <ArtifactAttachment attachment={ATTACHMENT} devUser="user-a" fallback={<p>fallback</p>} onAction={onAction} />);
    await waitFor(() => expect(container.querySelector('iframe')).not.toBeNull());
    const frame = container.querySelector('iframe')!;
    const nonce = /var n="([^"]+)"/.exec(frame.getAttribute('srcdoc') ?? '')?.[1];
    await act(async () => {});  // để effect đăng ký lắng nghe tin của thẻ chạy xong trước khi "bấm"
    act(() => {
      window.dispatchEvent(new MessageEvent('message', { data: { type: 'cai-card:action', prompt: 'giả mạo', nonce } }));
      window.dispatchEvent(new MessageEvent('message', {
        data: { type: 'cai-card:action', prompt: '  Giao xưởng khôi phục xe  ', nonce }, source: frame.contentWindow }));
    });
    expect(onAction).toHaveBeenCalledTimes(1);
    expect(onAction).toHaveBeenCalledWith('Giao xưởng khôi phục xe');
  });
});


describe('artifact đính kèm: cùng khung với thẻ trên workspace (Spec 068 §8.3, §8.4)', () => {
  const AS_OF = '2026-10-14T01:00:00+00:00';
  const FILE = (extra: object = {}) => `<!--cai-artifact ${JSON.stringify({ title: 'Dashboard đội xe', artifact_key: 'dashboard-doi-xe',
    sources: [{ key: 'dashboard', agent_id: 'gsm-quan-ly-doi-xe', tool_id: 'fleet_get_dashboard', args: {} }],
    data: { dashboard: { moc: { tong_xe: 400 } } }, data_as_of: AS_OF, ...extra })}-->\n<k-stats><k-stat label="Xe" bind="dashboard.moc.tong_xe"></k-stat></k-stats>`;

  it('đọc artifact_key ở dòng đầu file (thẻ dựng từ thẻ Template)', () => {
    expect(parseArtifactDocument(FILE()).artifactKey).toBe('dashboard-doi-xe');
    expect(parseArtifactDocument(FILE({ artifact_key: '' })).artifactKey).toBeUndefined();
    expect(parseArtifactDocument('<!--cai-artifact {"title":"A"}-->\n<p/>')).not.toHaveProperty('artifactKey');
  });

  it('khung: tiêu đề, mốc, nút Ghim, menu ⋯; không prompt · agent, version hay chữ "sắp có"; rộng bằng cột (không trần 720px)', async () => {
    stubFetch((url) => (url.includes('/files/cf_9/content') ? new Response(FILE()) : undefined));
    renderWithToaster(<ArtifactAttachment attachment={ATTACHMENT} devUser="user-a" fallback={<p>fallback</p>} />);
    const card = await screen.findByTestId('artifact-attachment');
    expect(await within(card).findByRole('heading', { name: 'Dashboard đội xe' })).toBeInTheDocument();  // chờ file thẻ tải xong
    expect(await within(card).findByTestId('data-as-of')).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: /Ghim vào workspace/ })).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: 'Thao tác' })).toBeInTheDocument();
    expect(within(card).queryByText(/Version|Bản \d|sắp có|Nguồn:|Agent dựng/i)).toBeNull();
    expect(card.className).not.toMatch(/max-w-\[720px\]/);
    expect(card.className).toContain('w-full');
    expect(card.querySelector('footer')).toBeNull();
  });

  it('cùng HtmlCard và cùng bộ component với thẻ trên workspace: tài liệu khung có đúng CSS + script component của platform', async () => {
    stubFetch((url) => (url.includes('/files/cf_9/content') ? new Response(FILE()) : undefined));
    const { container } = renderWithToaster(<ArtifactAttachment attachment={ATTACHMENT} devUser="user-a" fallback={<p>fallback</p>} />);
    await waitFor(() => expect(container.querySelector('iframe')).not.toBeNull());
    const doc = container.querySelector('iframe')!.getAttribute('srcdoc')!;
    const expected = buildCardDocument('', 'n', '--fg:#000');
    const kit = (text: string) => text.slice(text.lastIndexOf('<script>'), text.lastIndexOf('</script>'));
    expect(kit(doc)).toBe(kit(expected));
    expect(doc).toContain('<k-stats><k-stat label="Xe" bind="dashboard.moc.tong_xe"></k-stat></k-stats>');
    expect(doc).toContain('"tong_xe":400');
  });

  it('menu ⋯ → Dựng lại gửi câu kèm file_id của thẻ và artifact_key (giữ bố cục) qua onAction; không có onAction thì mục bị khoá', async () => {
    stubFetch((url) => (url.includes('/files/cf_9/content') ? new Response(FILE()) : undefined));
    const onAction = vi.fn();
    const { unmount } = renderWithToaster(<ArtifactAttachment attachment={ATTACHMENT} devUser="user-a" fallback={<p>fallback</p>} onAction={onAction} />);
    const card = await screen.findByTestId('artifact-attachment');
    await waitFor(() => expect(within(card).getByRole('button', { name: /Ghim vào workspace/ })).toBeEnabled());
    fireEvent.click(within(card).getByRole('button', { name: 'Thao tác' }));
    fireEvent.click(within(screen.getByRole('menu')).getByRole('menuitem', { name: /Dựng lại/ }));
    expect(onAction).toHaveBeenCalledTimes(1);
    const sent = onAction.mock.calls[0][0] as string;
    expect(sent).toContain('Dựng lại artifact “Dashboard đội xe”');
    expect(sent).toContain('file_id cf_9');
    expect(sent).toContain('giữ nguyên bố cục');
    expect(sent).toContain('artifact_key');
    expect(sent).toContain('“dashboard-doi-xe”');          // thẻ biết key (dòng đầu file) nên nêu thẳng
    expect(screen.queryByRole('menu')).toBeNull();
    unmount();
    renderWithToaster(<ArtifactAttachment attachment={ATTACHMENT} devUser="user-a" fallback={<p>fallback</p>} />);
    const bare = await screen.findByTestId('artifact-attachment');
    await waitFor(() => expect(within(bare).getByRole('button', { name: /Ghim vào workspace/ })).toBeEnabled());
    fireEvent.click(within(bare).getByRole('button', { name: 'Thao tác' }));
    expect(within(screen.getByRole('menu')).getByRole('menuitem', { name: /Dựng lại/ })).toBeDisabled();
  });
});
