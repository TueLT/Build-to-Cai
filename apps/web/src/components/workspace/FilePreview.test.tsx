import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { FilePreviewView, MessageAttachment } from '../../api/client';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { MessageAttachments } from './FileAttachments';

/** File agent tạo, tổng hợp (Spec 140 §8b, CV-12), không phải dữ liệu thật. */
const OWNER = 'user-files-owner';

function file(file_id: string, name: string, mime_type: string, kind: MessageAttachment['kind'] = 'file'): MessageAttachment {
  return { file_id, name, mime_type, kind, size_bytes: 2048, deleted: false };
}

function view(item: MessageAttachment, preview: Partial<FilePreviewView>): FilePreviewView {
  return { file_id: item.file_id, name: item.name, mime_type: item.mime_type, kind: item.kind, size_bytes: item.size_bytes,
    preview: 'none', table: null, text: null, ...preview } as FilePreviewView;
}

async function openPreview(item: MessageAttachment, response: Response) {
  const stub = stubFetch((url) => {
    if (url.includes(`/files/${item.file_id}/preview`)) return response;
    if (url.includes(`/files/${item.file_id}/content`)) return new Response('x');
    return undefined;
  });
  render(<MessageAttachments attachments={[item]} devUser={OWNER} downloadCard />);
  fireEvent.click(screen.getAllByRole('button', { name: `Xem trước ${item.name}` })[0]);
  const dialog = await screen.findByRole('dialog', { name: item.name });
  return { stub, dialog };
}

describe('Xem trước file agent tạo (Spec 140 §8b)', () => {
  beforeEach(() => {
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:test'), revokeObjectURL: vi.fn() }));
  });

  it('bảng: tiêu đề cột, các dòng đầu, số dòng và sheet; Tải xuống trong hộp thoại tải đúng file', async () => {
    const item = file('cf_xlsx', 'ton-kho.xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'table');
    const { stub, dialog } = await openPreview(item, jsonResponse(view(item, { preview: 'table', table: {
      columns: ['kho', 'so_luong'], rows: [['kho-a', '10'], ['kho-b', '7']], row_count: 340, column_count: 2,
      sheets: [{ name: 'Tuần 42', row_count: 340, column_count: 2 }, { name: 'Ghi chú', row_count: 3, column_count: 1 }] } })));
    const table = await within(dialog).findByRole('table');
    expect(within(table).getAllByRole('columnheader').map((cell) => cell.textContent)).toEqual(['kho', 'so_luong']);
    expect(within(table).getAllByRole('row')).toHaveLength(3);
    expect(dialog).toHaveTextContent('Hiện 2 / 340 dòng đầu · Sheet đầu tiên; tệp có 2 sheet');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tải về ton-kho.xlsx' }));
    await waitFor(() => expect(stub.callsTo('/files/cf_xlsx/content')).toHaveLength(1));
  });

  it('Markdown hiện đã định dạng; JSON định dạng lại; chữ dài báo chỉ hiện phần đầu', async () => {
    const md = file('cf_md', 'tong-hop.md', 'text/markdown', 'text');
    const first = await openPreview(md, jsonResponse(view(md, { preview: 'text',
      text: { content: '# Tổng hợp\n\n- kho-a thiếu 3 thùng', chars: 30, truncated: false, format: 'markdown', pages: null } })));
    expect(await within(first.dialog).findByRole('heading', { name: 'Tổng hợp' })).toBeInTheDocument();
    expect(within(first.dialog).getByRole('listitem')).toHaveTextContent('kho-a thiếu 3 thùng');
    cleanup();

    const json = file('cf_json', 'cau-hinh.json', 'application/json', 'text');
    const second = await openPreview(json, jsonResponse(view(json, { preview: 'text',
      text: { content: '{"kho":"kho-a","so_luong":10}', chars: 28, truncated: false, format: 'json', pages: null } })));
    expect(await within(second.dialog).findByTestId('file-preview-text')).toHaveTextContent('"kho": "kho-a",');
    cleanup();

    const doc = file('cf_docx', 'bao-cao.docx', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document');
    const third = await openPreview(doc, jsonResponse(view(doc, { preview: 'text',
      text: { content: 'Báo cáo tuần', chars: 45000, truncated: true, format: 'plain', pages: 12 } })));
    expect(await within(third.dialog).findByText('Báo cáo tuần')).toBeInTheDocument();
    expect(third.dialog).toHaveTextContent('12 trang · Hiện 12 / 45,000 ký tự đầu. Tải về để xem hết.');
  });

  it('ảnh hiện cỡ lớn; loại không xem trước được nói tải về; file đã xóa báo rõ', async () => {
    const image = file('cf_png', 'bieu-do.png', 'image/png', 'image');
    const first = await openPreview(image, jsonResponse(view(image, { preview: 'image' })));
    expect(await within(first.dialog).findByRole('img', { name: 'bieu-do.png' })).toHaveAttribute('src', 'blob:test');
    cleanup();

    const binary = file('cf_bin', 'mo-hinh.bin', 'application/octet-stream');
    const second = await openPreview(binary, jsonResponse(view(binary, { preview: 'none' })));
    expect(await within(second.dialog).findByText(/Chưa xem trước được loại tệp này/)).toBeInTheDocument();
    cleanup();

    const gone = file('cf_gone', 'cu.csv', 'text/csv', 'table');
    const third = await openPreview(gone, errorResponse(410, 'file_deleted', 'File đã bị xóa.'));
    expect(await within(third.dialog).findByRole('alert')).toHaveTextContent('file đã xóa');
  });
});
