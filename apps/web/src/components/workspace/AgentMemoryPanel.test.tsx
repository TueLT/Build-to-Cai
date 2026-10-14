import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { AgentMemoryPanel } from './AgentMemoryPanel';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { renderWithToaster } from '../../test/renderWithToaster';

/** Kết quả thao tác (đã lưu, đã xóa…) là thông báo đẩy (common/Toaster), nằm ngoài panel. */
const toasts = () => within(screen.getByRole('region', { name: 'Thông báo trạng thái' }));

/** Test panel Memory (Spec 054): dữ liệu tổng hợp theo contract `/api/v1/agents/{id}/memory*`, không gọi API thật. */
const USER = 'user-sample-admin';
const AGENT = 'sample-orchestrator';

const LIST = {
  agent_id: AGENT,
  items: [
    { path: '/memories/shared/MEMORY.md', revision: 3, size_bytes: 2600, updated_at: '2026-10-03T00:00:00+00:00' },
    { path: '/memories/shared/feedback/testing.md', revision: 1, size_bytes: 120, updated_at: '2026-10-03T00:00:00+00:00' },
  ],
  limits: { index_path: '/memories/shared/MEMORY.md', max_lines: 200, max_chars: 25600 },
};

const CONTENT = {
  agent_id: AGENT, path: '/memories/shared/MEMORY.md', content: '- tiến độ rà soát kho', revision: 3,
  size_bytes: 26, updated_at: '2026-10-03T00:00:00+00:00',
};

describe('AgentMemoryPanel', () => {
  it('hiện danh sách file và mở nội dung để sửa', async () => {
    const stub = stubFetch((url, init) => {
      if (url.includes('/memory') && (!init?.method || init.method === 'GET') && url.endsWith('/memory')) {
        return jsonResponse(LIST);
      }
      if (url.includes('/memory/content')) return jsonResponse(CONTENT);
      return undefined;
    });
    renderWithToaster(<AgentMemoryPanel agentId={AGENT} devUser={USER} />);
    await waitFor(() => expect(screen.getAllByTestId('agent-memory-file').length).toBe(2));
    expect(screen.getByText(/MEMORY\.md/)).toBeTruthy();
    fireEvent.click(screen.getAllByTestId('agent-memory-file')[0]);
    const editor = await waitFor(() => screen.getByTestId('agent-memory-editor'));
    expect(editor).toBeTruthy();
    await waitFor(() => {
      const textarea = screen.getByLabelText(/Nội dung file memory/) as HTMLTextAreaElement;
      expect(textarea.value).toBe(CONTENT.content);
    });
    expect(stub.callsTo('/memory/content')[0].headers['X-Dev-User']).toBe(USER);
  });

  it('lưu ghi đè bằng PUT với path + content', async () => {
    stubFetch((url, init) => {
      if (url.endsWith('/memory')) return jsonResponse(LIST);
      if (url.includes('/memory/content') && init?.method === 'PUT') return jsonResponse({ ...CONTENT, revision: 4 });
      if (url.includes('/memory/content')) return jsonResponse(CONTENT);
      return undefined;
    });
    renderWithToaster(<AgentMemoryPanel agentId={AGENT} devUser={USER} />);
    await waitFor(() => expect(screen.getAllByTestId('agent-memory-file').length).toBe(2));
    fireEvent.click(screen.getAllByTestId('agent-memory-file')[0]);
    const textarea = await waitFor(() => screen.getByLabelText(/Nội dung file memory/) as HTMLTextAreaElement);
    fireEvent.change(textarea, { target: { value: '- bản sửa của người' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu' }));
    expect(await toasts().findByText(/Đã lưu/)).toBeInTheDocument();
  });

  it('xóa file gọi DELETE và làm mới danh sách', async () => {
    let deleted = false;
    stubFetch((url, init) => {
      if (url.endsWith('/memory')) return jsonResponse(deleted ? { ...LIST, items: [] } : LIST);
      if (url.includes('/memory/content') && init?.method === 'DELETE') {
        deleted = true;
        return jsonResponse({ agent_id: AGENT, deleted: ['/memories/shared/MEMORY.md'] });
      }
      if (url.includes('/memory/content')) return jsonResponse(CONTENT);
      return undefined;
    });
    renderWithToaster(<AgentMemoryPanel agentId={AGENT} devUser={USER} />);
    await waitFor(() => expect(screen.getAllByTestId('agent-memory-file').length).toBe(2));
    fireEvent.click(screen.getAllByTestId('agent-memory-file')[0]);
    await waitFor(() => expect(screen.getByTestId('agent-memory-editor')).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: 'Xóa' }));
    expect(await toasts().findByText(/Đã xóa/)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId('agent-memory-empty')).toBeTruthy());
  });

  it('tạo file mới từ UI: PUT path chuẩn hóa /memories/shared/… rồi mở editor rỗng', async () => {
    let createdPath: string | null = null;
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/memory')) {
        const items = createdPath
          ? [...LIST.items, { path: createdPath, revision: 1, size_bytes: 0,
                              updated_at: '2026-10-04T00:00:00+00:00' }]
          : LIST.items;
        return jsonResponse({ ...LIST, items });
      }
      if (url.includes('/memory/content') && init?.method === 'PUT') {
        const body = JSON.parse(String(init.body));
        createdPath = body.path;
        return jsonResponse({ agent_id: AGENT, path: body.path, content: body.content, revision: 1,
                              size_bytes: 0, updated_at: '2026-10-04T00:00:00+00:00' });
      }
      if (url.includes('/memory/content')) return jsonResponse(CONTENT);
      return undefined;
    });
    renderWithToaster(<AgentMemoryPanel agentId={AGENT} devUser={USER} />);
    await waitFor(() => expect(screen.getAllByTestId('agent-memory-file').length).toBe(2));
    const input = screen.getByLabelText(/Tạo file memory mới/) as HTMLInputElement;
    fireEvent.change(input, { target: { value: 'notes/testing.md' } });
    fireEvent.click(screen.getByRole('button', { name: 'Tạo file' }));
    expect(await toasts().findByText(/Đã tạo file memory./)).toBeInTheDocument();
    // PUT gửi đúng path đã chuẩn hóa + nội dung rỗng.
    const put = stub.callsTo('/memory/content').find((call) => call.method === 'PUT');
    expect(put?.body).toEqual({ path: '/memories/shared/notes/testing.md', content: '' });
    const textarea = screen.getByLabelText(/Nội dung file memory/) as HTMLTextAreaElement;
    expect(textarea.value).toBe('');
    // List được tải lại: file mới vào danh sách.
    await waitFor(() => expect(screen.getAllByTestId('agent-memory-file').length).toBe(3));
  });

  it('tạo file đã tồn tại thì chỉ mở để sửa, không ghi đè', async () => {
    stubFetch((url, init) => {
      if (url.endsWith('/memory')) return jsonResponse(LIST);
      if (url.includes('/memory/content') && init?.method === 'PUT') {
        throw new Error('không được PUT khi file đã có');
      }
      if (url.includes('/memory/content')) return jsonResponse(CONTENT);
      return undefined;
    });
    renderWithToaster(<AgentMemoryPanel agentId={AGENT} devUser={USER} />);
    await waitFor(() => expect(screen.getAllByTestId('agent-memory-file').length).toBe(2));
    const input = screen.getByLabelText(/Tạo file memory mới/) as HTMLInputElement;
    fireEvent.change(input, { target: { value: '/memories/shared/MEMORY.md' } });
    fireEvent.click(screen.getByRole('button', { name: 'Tạo file' }));
    expect(await toasts().findByText(/đang mở để sửa/)).toBeInTheDocument();
    const textarea = await waitFor(() => screen.getByLabelText(/Nội dung file memory/) as HTMLTextAreaElement);
    expect(textarea.value).toBe(CONTENT.content);
  });

  it('không có memory.read (403) thì hiện thông báo lịch sự', async () => {
    stubFetch(() => errorResponse(403, 'denied', 'missing grant'));
    renderWithToaster(<AgentMemoryPanel agentId={AGENT} devUser={USER} />);
    await waitFor(() => expect(screen.getByTestId('agent-memory-no-access')).toBeTruthy());
  });
  it('Spec 063 §3: chia hai nhóm — kho chung và kho riêng của người xem; user/… tạo vào kho riêng', async () => {
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/memory')) {
        return jsonResponse({ ...LIST, items: [...LIST.items, { path: '/memories/user/so-thich.md', revision: 1,
          size_bytes: 30, updated_at: '2026-10-03T00:00:00+00:00' }] });
      }
      if (url.includes('/memory/content') && init?.method === 'PUT') {
        const body = JSON.parse(String(init.body));
        return jsonResponse({ agent_id: AGENT, path: body.path, content: body.content, revision: 1,
                              size_bytes: 0, updated_at: '2026-10-04T00:00:00+00:00' });
      }
      if (url.includes('/memory/content')) return jsonResponse(CONTENT);
      return undefined;
    });
    renderWithToaster(<AgentMemoryPanel agentId={AGENT} devUser={USER} />);
    expect(await screen.findByTestId('agent-memory-shared')).toHaveTextContent('Chung');
    expect(screen.getByTestId('agent-memory-user')).toHaveTextContent('Của riêng bạn');
    fireEvent.change(screen.getByLabelText(/Tạo file memory mới/), { target: { value: 'user/ngon-ngu.md' } });
    fireEvent.click(screen.getByRole('button', { name: 'Tạo file' }));
    await waitFor(() => expect(stub.callsTo('/memory/content').find((call) => call.method === 'PUT')?.body)
      .toEqual({ path: '/memories/user/ngon-ngu.md', content: '' }));
  });
});
