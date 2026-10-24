import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, type ConversationFileView, type MessageAttachment } from '../../api/client';
import type { ComposerAttachment } from '../../api/useConversation';
import { changeLanguage } from '../../i18n';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { ComposerAttachmentChips, ConversationFilesPanel, MessageAttachments } from './FileAttachments';

/** File tổng hợp (Spec 026), không phải dữ liệu thật. */
const OWNER = 'user-files-owner';
/** Nội dung file cho fetch giả: chuỗi, không bọc `Blob` của jsdom (undici của Node 22 gọi `.stream()` mà jsdom không có). */
const fileResponse = () => new Response('x');

const FILE: ConversationFileView = {
  file_id: 'cf_1', conversation_id: 'conv-1', uploader_ref: OWNER, name: 'ton-kho.csv', mime_type: 'text/csv',
  kind: 'table', size_bytes: 2048, sha256: 'a'.repeat(64),
  table_meta: { row_count: 3, column_count: 2, columns: ['kho', 'so_luong'], sheets: [] },
  created_at: '2026-09-29T08:00:00Z', deleted_at: null,
};

describe('FileAttachments', () => {
  beforeEach(() => {
    vi.stubGlobal('URL', Object.assign(URL, {
      createObjectURL: vi.fn(() => 'blob:test'), revokeObjectURL: vi.fn(),
    }));
  });
  afterEach(async () => { await changeLanguage('vi'); });

  it('chip hiện tiến độ tải lên, lỗi rõ theo mã, bỏ được file trước khi gửi', () => {
    const onRemove = vi.fn();
    const items: ComposerAttachment[] = [
      { localId: 'a', name: 'ghi-chu.txt', size: 10, status: 'uploading', progress: 0.4 },
      { localId: 'b', name: 'trinh-chieu.pptx', size: 10, status: 'error', progress: 0,
        error: new ApiError(415, { code: 'file_type_not_allowed', message: 'x' }) },
      { localId: 'c', name: 'lon.csv', size: 10, status: 'error', progress: 0,
        error: new ApiError(413, { code: 'file_too_large', message: 'x' }) },
      { localId: 'd', name: 'anh.png', size: 2048, status: 'ready', progress: 1, fileId: 'cf_2' },
    ];
    render(<ComposerAttachmentChips items={items} onRemove={onRemove} />);
    expect(screen.getByRole('progressbar', { name: 'Đang tải lên ghi-chu.txt' })).toHaveAttribute('aria-valuenow', '40');
    const alerts = screen.getAllByRole('alert').map((item) => item.textContent);
    expect(alerts).toEqual(['trinh-chieu.pptx: chỉ nhận CSV, XLSX, TXT, MD, JSON, PNG, JPG, PDF, DOCX.',
      'lon.csv: file quá lớn.']);
    expect(screen.getByText('2.0 KB')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Bỏ anh.png' }));
    expect(onRemove).toHaveBeenCalledWith('d');
  });

  it('Spec 169: tài liệu PDF/DOCX — đang đọc chữ, số trang, bản scan không có chữ, PDF có mật khẩu', () => {
    const items: ComposerAttachment[] = [
      { localId: 'a', name: 'brief.pdf', size: 10, status: 'uploading', progress: 1 },
      { localId: 'b', name: 'huong-dan.docx', size: 2048, status: 'ready', progress: 1, fileId: 'cf_2',
        textMeta: { format: 'docx', pages: 4, chars: 900, truncated: false } },
      { localId: 'c', name: 'scan.pdf', size: 2048, status: 'ready', progress: 1, fileId: 'cf_3',
        textMeta: { format: 'pdf', pages: 1, chars: 0, truncated: false } },
      { localId: 'd', name: 'dai.pdf', size: 2048, status: 'ready', progress: 1, fileId: 'cf_4',
        textMeta: { format: 'pdf', pages: 900, chars: 1_000_000, truncated: true } },
      { localId: 'e', name: 'khoa.pdf', size: 10, status: 'error', progress: 0,
        error: new ApiError(422, { code: 'file_encrypted', message: 'x' }) },
    ];
    render(<ComposerAttachmentChips items={items} onRemove={vi.fn()} />);
    expect(screen.getByRole('status')).toHaveTextContent('Đang đọc chữ trong brief.pdf…');
    expect(screen.queryByRole('progressbar')).toBeNull();
    expect(screen.getByText('2.0 KB · 4 trang')).toBeInTheDocument();
    expect(screen.getByText('Không có chữ đọc được (có thể là bản scan): agent không đọc được nội dung.')).toBeInTheDocument();
    expect(screen.getByText('Tài liệu dài: agent chỉ đọc được phần đầu.')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('khoa.pdf: PDF có mật khẩu. Bỏ mật khẩu rồi tải lên lại.');
  });

  it('Spec 063 §3, Spec 140 §8b: thẻ file dưới câu trả lời cuối — tên · cỡ · Xem trước, Tải xuống tải đúng file', async () => {
    const stub = stubFetch((url) => (url.includes('/files/') ? fileResponse() : undefined));
    const attachments: MessageAttachment[] = [
      { file_id: 'cf_xlsx', name: 'bao-cao.xlsx', mime_type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        kind: 'file', size_bytes: 12 * 1024, deleted: false },
      { file_id: 'cf_png', name: 'bieu-do.png', mime_type: 'image/png', kind: 'image', size_bytes: 2048, deleted: false },
    ];
    render(<MessageAttachments attachments={attachments} devUser={OWNER} downloadCard />);
    const open = screen.getByRole('button', { name: 'Xem trước bao-cao.xlsx' });
    expect(open).toHaveTextContent('bao-cao.xlsx');
    expect(open).toHaveTextContent('12.0 KB');
    expect(open).toHaveTextContent('Xem trước');
    const download = screen.getByRole('button', { name: 'Tải về bao-cao.xlsx' });
    expect(download).toHaveTextContent('Tải xuống');
    // Ảnh agent lưu: thumbnail mở xem trước (lối tắt cho chuột, ẩn với trình đọc màn hình và ngoài thứ tự Tab), kèm thẻ
    // xem trước / tải xuống.
    const thumbnail = await screen.findByRole('img', { name: 'bieu-do.png', hidden: true });
    expect(thumbnail.closest('button')).toHaveAttribute('tabindex', '-1');
    expect(screen.getAllByRole('button', { name: 'Xem trước bieu-do.png' })).toHaveLength(1);
    expect(screen.getByRole('button', { name: 'Tải về bieu-do.png' })).toHaveTextContent('Tải xuống');
    fireEvent.click(download);
    await waitFor(() => expect(stub.callsTo('/files/cf_xlsx/content')).toHaveLength(1));
  });

  it('tin nhắn: ảnh hiện thumbnail, file khác bấm tải về, file đã xóa ghi "file đã xóa"', async () => {
    const stub = stubFetch((url) => (url.includes('/files/') ? fileResponse() : undefined));
    const attachments: MessageAttachment[] = [
      { file_id: 'cf_img', name: 'anh.png', mime_type: 'image/png', kind: 'image', size_bytes: 10, deleted: false },
      { file_id: 'cf_csv', name: 'ton-kho.csv', mime_type: 'text/csv', kind: 'table', size_bytes: 10, deleted: false },
      { file_id: 'cf_old', name: 'cu.txt', mime_type: 'text/plain', kind: 'text', size_bytes: 10, deleted: true },
    ];
    render(<MessageAttachments attachments={attachments} devUser={OWNER} />);
    expect(await screen.findByRole('img', { name: 'anh.png' })).toHaveAttribute('src', 'blob:test');
    expect(stub.callsTo('/files/cf_img/content?disposition=inline')).toHaveLength(1);
    expect(screen.getByText('cu.txt').closest('li')).toHaveTextContent('file đã xóa');
    expect(screen.queryByRole('button', { name: 'Tải về cu.txt' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Tải về ton-kho.csv' }));
    await waitFor(() => expect(stub.callsTo('/files/cf_csv/content')).toHaveLength(1));
    expect(stub.callsTo('/files/cf_csv/content')[0].headers['X-Dev-User']).toBe(OWNER);
  });

  it('panel file của hội thoại: đính kèm lại, chỉ xóa được file mình tải lên', async () => {
    const other = { ...FILE, file_id: 'cf_9', name: 'cua-nguoi-khac.txt', kind: 'text' as const, uploader_ref: 'user-x',
      table_meta: null };
    const stub = stubFetch((url, init) => {
      if (url.includes('/conversations/conv-1/files')) return jsonResponse({ items: [FILE, other] });
      if (url.includes('/files/cf_1') && init?.method === 'DELETE') return jsonResponse({ ...FILE, deleted_at: 'x' });
      return undefined;
    });
    const onAttach = vi.fn();
    render(<ConversationFilesPanel conversationId="conv-1" devUser={OWNER} attachedIds={[]} onAttach={onAttach}
      onClose={vi.fn()} />);
    const dialog = await screen.findByRole('dialog', { name: 'File của cuộc trò chuyện' });
    expect(await within(dialog).findByText('3 dòng × 2 cột', { exact: false })).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Đính kèm lại ton-kho.csv' }));
    expect(onAttach).toHaveBeenCalledWith(FILE);
    expect(within(dialog).queryByRole('button', { name: 'Xóa cua-nguoi-khac.txt' })).toBeNull();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xóa ton-kho.csv' }));
    await waitFor(() => expect(stub.calls.filter((call) => call.method === 'DELETE')).toHaveLength(1));
  });

  it('panel ghi gốc của file: người tải lên hay agent lưu (Spec 031 §1, Q18)', async () => {
    const saved = { ...FILE, file_id: 'cf_7', name: 'bao-cao.docx', kind: 'file' as const, table_meta: null,
      origin: 'agent' as const, agent_id: 'agent-bao-cao', source_run_id: 'run-1' };
    stubFetch((url) => (url.includes('/conversations/conv-1/files') ? jsonResponse({ items: [FILE, saved] }) : undefined));
    render(<ConversationFilesPanel conversationId="conv-1" devUser={OWNER} attachedIds={[]} onAttach={vi.fn()}
      onClose={vi.fn()} />);
    const dialog = await screen.findByRole('dialog', { name: 'File của cuộc trò chuyện' });
    const origins = (await within(dialog).findAllByTestId('file-origin')).map((item) => item.textContent);
    // Danh bạ chưa tải trong test: hiện ref (không bịa tên).
    expect(origins[0]).toMatch(/^Tải lên bởi user-files-owner · /);
    expect(origins[1]).toMatch(/^agent-bao-cao tạo · /);
  });

  it('tiếng Anh', async () => {
    await changeLanguage('en');
    render(<ComposerAttachmentChips onRemove={vi.fn()} items={[{ localId: 'x', name: 'a.png', size: 1, status: 'error',
      progress: 0, error: new ApiError(422, { code: 'file_content_mismatch', message: 'x' }) }]} />);
    expect(screen.getByRole('alert')).toHaveTextContent('a.png: content does not match the file extension.');
  });
});
