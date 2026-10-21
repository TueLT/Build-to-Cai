import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useConversation } from './useConversation';
import { errorResponse, jsonResponse, stubFetch } from '../test/apiStub';

/** Spec 026: file đính kèm trong khung soạn tin (dữ liệu tổng hợp). */
const CONVERSATION = { conversation_id: 'conv-1', target_agent_id: 'file-lead', created_at: '2026-09-29T00:00:00Z',
  version: 1, title: null };

interface Sent { url: string; headers: Record<string, string>; body: FormData }

/** XMLHttpRequest giả: báo tiến độ rồi trả response do test đặt. */
class FakeXhr {
  static sent: Sent[] = [];
  static respond: (url: string) => { status: number; body: unknown } = () => ({ status: 500, body: {} });
  upload: { onprogress: ((event: { lengthComputable: boolean; loaded: number; total: number }) => void) | null } = { onprogress: null };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onabort: (() => void) | null = null;
  status = 0;
  responseText = '';
  private url = '';
  private headers: Record<string, string> = {};
  open(_method: string, url: string) { this.url = url; }
  setRequestHeader(name: string, value: string) { this.headers[name] = value; }
  abort() { this.onabort?.(); }
  getResponseHeader(_name: string): string | null { return null; }
  send(body: FormData) {
    FakeXhr.sent.push({ url: this.url, headers: this.headers, body });
    setTimeout(() => {
      this.upload.onprogress?.({ lengthComputable: true, loaded: 5, total: 10 });
      const reply = FakeXhr.respond(this.url);
      this.status = reply.status;
      this.responseText = JSON.stringify(reply.body);
      this.onload?.();
    }, 0);
  }
}

function uploaded(name: string, fileId: string) {
  return { file_id: fileId, conversation_id: 'conv-1', uploader_ref: 'user-files-owner', name, mime_type: 'text/csv',
    kind: 'table', size_bytes: 10, sha256: 'a'.repeat(64), table_meta: null, created_at: '2026-09-29T00:00:00Z',
    deleted_at: null };
}

function stubApi() {
  return stubFetch((url, init) => {
    if (url.endsWith('/conversations') && init?.method === 'POST') return jsonResponse(CONVERSATION, 201);
    if (url.includes('/messages') && init?.method === 'POST') {
      return jsonResponse({ request_id: 'req-1', message_id: 'msg-1', conversation_id: 'conv-1', status: 'queued',
        correlation_id: 'c' }, 202);
    }
    if (url.includes('/requests')) return jsonResponse({ items: [], next_cursor: null });
    if (url.includes('/messages')) return jsonResponse({ items: [], next_cursor: null });
    return errorResponse(404, 'not_found', url);
  });
}

describe('useConversation — file đính kèm', () => {
  beforeEach(() => {
    FakeXhr.sent = [];
    FakeXhr.respond = () => ({ status: 201, body: uploaded('ton-kho.csv', 'cf_1') });
    vi.stubGlobal('XMLHttpRequest', FakeXhr);
  });
  afterEach(() => vi.unstubAllGlobals());

  it('tải lên hội thoại đang mở, gửi tin kèm attachment_refs rồi xóa chip', async () => {
    const stub = stubApi();
    const hook = renderHook(() => useConversation('user-files-owner', vi.fn(), { revision: 0, fallback: false }));
    act(() => hook.result.current.openConversation(CONVERSATION));
    act(() => hook.result.current.attachFiles([new File(['kho,so_luong\n'], 'ton-kho.csv', { type: 'text/csv' })]));
    expect(hook.result.current.uploading).toBe(true);
    await waitFor(() => expect(hook.result.current.attachments[0]?.status).toBe('ready'));
    expect(hook.result.current.attachments[0].fileId).toBe('cf_1');
    expect(FakeXhr.sent[0].url).toBe('/api/v1/conversations/conv-1/files');
    expect(FakeXhr.sent[0].headers['X-Dev-User']).toBe('user-files-owner');
    expect(FakeXhr.sent[0].headers['Idempotency-Key']).toBeTruthy();
    expect((FakeXhr.sent[0].body.get('file') as File).name).toBe('ton-kho.csv');

    await act(() => hook.result.current.sendMessage('Tính tổng theo kho'));
    const posted = stub.calls.find((call) => call.method === 'POST' && call.url.includes('/messages'));
    expect(posted?.body).toEqual({ text: 'Tính tổng theo kho', target_agent_id: 'file-lead', attachment_refs: ['cf_1'] });
    expect(hook.result.current.attachments).toEqual([]);
  });

  it('chưa có hội thoại: tạo hội thoại trước khi tải lên; đuôi không nhận thì báo lỗi, không gọi API', async () => {
    const stub = stubApi();
    const hook = renderHook(() => useConversation('user-files-owner', vi.fn(), { revision: 0, fallback: false }, 'file-lead'));
    act(() => hook.result.current.attachFiles([
      new File(['PK'], 'trinh-chieu.pptx'),
      new File(['x'], 'ton-kho.csv', { type: 'text/csv' }),
    ]));
    const [rejected] = hook.result.current.attachments;
    expect(rejected.status).toBe('error');
    expect(rejected.error?.code).toBe('file_type_not_allowed');
    await waitFor(() => expect(hook.result.current.attachments[1]?.status).toBe('ready'));
    expect(stub.calls.filter((call) => call.method === 'POST' && call.url.endsWith('/conversations'))).toHaveLength(1);
    expect(hook.result.current.conversation?.conversation_id).toBe('conv-1');
    expect(FakeXhr.sent).toHaveLength(1);
  });

  it('lỗi của server (nội dung không khớp đuôi) hiện trên chip', async () => {
    stubApi();
    FakeXhr.respond = () => ({ status: 422, body: { code: 'file_content_mismatch', message: 'x', correlation_id: 'c',
      retryable: false } });
    const hook = renderHook(() => useConversation('user-files-owner', vi.fn(), { revision: 0, fallback: false }));
    act(() => hook.result.current.openConversation(CONVERSATION));
    act(() => hook.result.current.attachFiles([new File(['abc'], 'anh.png')]));
    await waitFor(() => expect(hook.result.current.attachments[0]?.status).toBe('error'));
    expect(hook.result.current.attachments[0].error?.code).toBe('file_content_mismatch');
    act(() => hook.result.current.removeAttachment(hook.result.current.attachments[0].localId));
    expect(hook.result.current.attachments).toEqual([]);
  });
});
