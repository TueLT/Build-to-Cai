import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { MessageAttachment } from '../../api/client';
import { changeLanguage } from '../../i18n';
import { errorResponse, stubFetch } from '../../test/apiStub';
import { MessageAttachments } from './FileAttachments';
import { HTML_PREVIEW_MAX_BYTES } from './HtmlPreview';

/** Spec 067 §1: file HTML agent lưu hiện inline dưới câu trả lời cuối. Dữ liệu tổng hợp. */
const OWNER = 'user-html-owner';
const HTML = '<!doctype html><html><body><h1>Bảng điều khiển</h1></body></html>';

function htmlFile(overrides: Partial<MessageAttachment> = {}): MessageAttachment {
  return { file_id: 'cf_html', name: 'dashboard-doi-xe_2026-10-12.html', mime_type: 'text/html', kind: 'file',
    size_bytes: HTML.length, deleted: false, ...overrides };
}

function stubContent(status = 200) {
  return stubFetch((url) => {
    if (!url.includes('/files/')) return undefined;
    return status === 200 ? new Response(HTML, { headers: { 'content-type': 'text/html' } })
      : errorResponse(status, 'internal_error', 'lỗi');
  });
}

describe('HtmlPreview', () => {
  beforeEach(() => {
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:test'), revokeObjectURL: vi.fn() }));
  });
  afterEach(async () => { await changeLanguage('vi'); });

  it('file text/html của agent → iframe srcdoc không có sandbox (PoC §1), nút Tải xuống; file khác giữ thẻ', async () => {
    const stub = stubContent();
    const xlsx: MessageAttachment = { file_id: 'cf_xlsx', name: 'bao-cao.xlsx', kind: 'file', size_bytes: 2048,
      mime_type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', deleted: false };
    render(<MessageAttachments attachments={[htmlFile(), xlsx]} devUser={OWNER} downloadCard />);
    const frame = await screen.findByTitle('Xem trước dashboard-doi-xe_2026-10-12.html');
    expect(frame.tagName).toBe('IFRAME');
    expect(frame).toHaveAttribute('srcdoc', HTML);
    // Quyết định PoC của Project Lead (Spec 067 §1, Q1): chưa sandbox — chuyển sang sandbox là TODO §6.
    expect(frame.hasAttribute('sandbox')).toBe(false);
    expect(stub.callsTo('/files/cf_html/content')[0].headers['X-Dev-User']).toBe(OWNER);
    const preview = screen.getByTestId('html-preview');
    expect(preview).toHaveTextContent('dashboard-doi-xe_2026-10-12.html');
    fireEvent.click(within(preview).getByRole('button', { name: 'Tải về dashboard-doi-xe_2026-10-12.html' }));
    await waitFor(() => expect(stub.callsTo('/files/cf_html/content')).toHaveLength(2));
    expect(screen.getByRole('button', { name: 'Tải về bao-cao.xlsx' })).toHaveTextContent('Tải xuống');
  });

  it('khung co giãn theo chiều cao trang, trần 900 px', async () => {
    stubContent();
    render(<MessageAttachments attachments={[htmlFile()]} devUser={OWNER} downloadCard />);
    const frame = await screen.findByTitle('Xem trước dashboard-doi-xe_2026-10-12.html') as HTMLIFrameElement;
    const root = frame.contentDocument!.documentElement;
    Object.defineProperty(root, 'scrollHeight', { configurable: true, value: 612 });
    fireEvent.load(frame);
    expect(frame.style.height).toBe('612px');
    Object.defineProperty(root, 'scrollHeight', { configurable: true, value: 5000 });
    fireEvent.load(frame);
    expect(frame.style.height).toBe('900px');
  });

  it('vượt 2 MB → chỉ thẻ tải xuống, không tải nội dung', () => {
    const stub = stubContent();
    render(<MessageAttachments attachments={[htmlFile({ size_bytes: HTML_PREVIEW_MAX_BYTES + 1 })]} devUser={OWNER}
      downloadCard />);
    expect(screen.queryByTestId('html-preview')).toBeNull();
    expect(screen.getByRole('button', { name: 'Tải về dashboard-doi-xe_2026-10-12.html' })).toHaveTextContent('Tải xuống');
    expect(stub.calls).toHaveLength(0);
  });

  it('tải lỗi → thẻ tải xuống như cũ', async () => {
    stubContent(500);
    render(<MessageAttachments attachments={[htmlFile()]} devUser={OWNER} downloadCard />);
    const card = await screen.findByTestId('download-card-action');
    expect(card.closest('button')).toHaveAccessibleName('Tải về dashboard-doi-xe_2026-10-12.html');
    expect(screen.queryByTestId('html-preview')).toBeNull();
    expect(document.querySelector('iframe')).toBeNull();
  });

  it('chỉ file agent ở thẻ dưới câu trả lời: tin thường không hiện HTML inline', () => {
    const stub = stubContent();
    render(<MessageAttachments attachments={[htmlFile()]} devUser={OWNER} />);
    expect(screen.queryByTestId('html-preview')).toBeNull();
    expect(stub.calls).toHaveLength(0);
  });

  it('Phóng to mở dialog toàn màn hình cùng nội dung, Esc đóng', async () => {
    stubContent();
    render(<MessageAttachments attachments={[htmlFile()]} devUser={OWNER} downloadCard />);
    await screen.findByTitle('Xem trước dashboard-doi-xe_2026-10-12.html');
    fireEvent.click(screen.getByRole('button', { name: 'Phóng to dashboard-doi-xe_2026-10-12.html' }));
    const dialog = screen.getByRole('dialog', { name: 'Xem toàn màn hình dashboard-doi-xe_2026-10-12.html' });
    const frame = within(dialog).getByTitle('Xem trước dashboard-doi-xe_2026-10-12.html');
    expect(frame).toHaveAttribute('srcdoc', HTML);
    expect(frame.hasAttribute('sandbox')).toBe(false);
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Phóng to dashboard-doi-xe_2026-10-12.html' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Đóng' }));
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('tiếng Anh', async () => {
    await changeLanguage('en');
    stubContent();
    render(<MessageAttachments attachments={[htmlFile()]} devUser={OWNER} downloadCard />);
    await screen.findByTitle('Preview of dashboard-doi-xe_2026-10-12.html');
    expect(screen.getByRole('button', { name: 'Expand dashboard-doi-xe_2026-10-12.html' })).toHaveTextContent('Expand');
  });
});
