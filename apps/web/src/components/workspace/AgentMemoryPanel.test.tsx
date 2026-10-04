import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { AgentMemoryPanel } from './AgentMemoryPanel';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

/** Test panel Memory (F16): một file duy nhất, tự tạo — dữ liệu tổng hợp theo contract
 * `/api/v1/agents/{id}/memory*`, không gọi API thật. */
const USER = 'user-sample-admin';
const AGENT = 'sample-orchestrator';
const PATH = '/memories/MEMORY.md';

const VIEW = {
  agent_id: AGENT, path: PATH, revision: 3, size_bytes: 2600,
  updated_at: '2026-10-03T00:00:00+00:00',
  limits: { memory_path: PATH, max_lines: 200, max_chars: 25600 },
};

const CONTENT = {
  agent_id: AGENT, path: PATH, content: '- user yêu cầu lưu: quy trình xuất kho', revision: 3,
  size_bytes: 40, updated_at: '2026-10-03T00:00:00+00:00',
};

describe('AgentMemoryPanel', () => {
  it('một file duy nhất: nạp sẵn nội dung để sửa', async () => {
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/memory') && (!init?.method || init.method === 'GET')) return jsonResponse(VIEW);
      if (url.includes('/memory/content')) return jsonResponse(CONTENT);
      return undefined;
    });
    render(<AgentMemoryPanel agentId={AGENT} devUser={USER} />);
    const editor = await waitFor(() => screen.getByTestId('agent-memory-editor'));
    expect(editor).toBeTruthy();
    expect(screen.getByText(/MEMORY\.md/)).toBeTruthy();
    const textarea = await waitFor(() => {
      const el = screen.getByLabelText(/Nội dung memory/) as HTMLTextAreaElement;
      expect(el.value).toBe(CONTENT.content);
      return el;
    });
    expect(textarea.value).toBe(CONTENT.content);
    expect(stub.callsTo('/memory/content')[0].headers['X-Dev-User']).toBe(USER);
  });

  it('lưu ghi đè bằng PUT chỉ với content (path do platform quản)', async () => {
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/memory')) return jsonResponse(VIEW);
      if (url.includes('/memory/content') && init?.method === 'PUT') return jsonResponse({ ...CONTENT, revision: 4 });
      if (url.includes('/memory/content')) return jsonResponse(CONTENT);
      return undefined;
    });
    render(<AgentMemoryPanel agentId={AGENT} devUser={USER} />);
    const textarea = await waitFor(() => screen.getByLabelText(/Nội dung memory/) as HTMLTextAreaElement);
    fireEvent.change(textarea, { target: { value: '- bản sửa của người' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu' }));
    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('Đã lưu'));
    const put = stub.callsTo('/memory/content').find((call) => call.method === 'PUT');
    expect(put?.body).toEqual({ content: '- bản sửa của người' });
  });

  it('reset gọi DELETE rồi nạp lại stub', async () => {
    let reset = false;
    stubFetch((url, init) => {
      if (url.endsWith('/memory')) return jsonResponse(reset ? { ...VIEW, revision: 4, size_bytes: 90 } : VIEW);
      if (url.includes('/memory/content') && init?.method === 'DELETE') {
        reset = true;
        return jsonResponse({ agent_id: AGENT, path: PATH, revision: 4 });
      }
      if (url.includes('/memory/content')) {
        return jsonResponse(reset
          ? { ...CONTENT, content: '# Persistent memory\n\n(Chưa có ghi chú nào…)', revision: 4, size_bytes: 90 }
          : CONTENT);
      }
      return undefined;
    });
    render(<AgentMemoryPanel agentId={AGENT} devUser={USER} />);
    await waitFor(() => {
      const el = screen.getByLabelText(/Nội dung memory/) as HTMLTextAreaElement;
      expect(el.value).toBe(CONTENT.content);
    });
    fireEvent.click(screen.getByRole('button', { name: 'Reset' }));
    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('Đã reset'));
    await waitFor(() => expect((screen.getByLabelText(/Nội dung memory/) as HTMLTextAreaElement).value)
      .toContain('Persistent memory'));
  });

  it('không có memory.read (403) thì hiện thông báo lịch sự', async () => {
    stubFetch(() => errorResponse(403, 'denied', 'missing grant'));
    render(<AgentMemoryPanel agentId={AGENT} devUser={USER} />);
    await waitFor(() => expect(screen.getByTestId('agent-memory-no-access')).toBeTruthy());
  });
});
