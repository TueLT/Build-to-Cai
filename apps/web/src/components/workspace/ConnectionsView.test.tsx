import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { ConnectionsView, useConnectionsAccess } from './ConnectionsView';
import { Sidebar } from './Sidebar';
import { DEV_PERSONAS } from '../../api/identities';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

/** Dữ liệu tổng hợp theo contract `/api/v1/connectors` (Spec 016); không phải dữ liệu thật. */
const ADMIN = 'user-b-admin';
const T0 = '2026-09-27T08:00:00Z';

const LISTING = {
  template_version: 4,
  items: [
    { connector_id: 'servicedesk', name: 'Bàn dịch vụ (fixture)', description: 'Fixture tổng hợp', origin: 'http://127.0.0.1:8765',
      risk_tier: 'R', enabled: true, tools: [{ tool_id: 'ticket_lookup', remote_tool: 'lookup_ticket', bound_agents: ['kb-researcher'] }],
      reachability: 'reachable', error_code: null, latency_ms: 5, checked_at: T0 },
    { connector_id: 'google-workspace', name: 'Google Drive và Sheets', description: 'Chỉ đọc', origin: 'http://127.0.0.1:8766',
      risk_tier: 'RX', enabled: false, tools: [], reachability: 'unreachable', error_code: 'unavailable', latency_ms: 3, checked_at: T0 },
  ],
};

const PREVIEW = {
  connector_id: 'google-workspace', origin: 'http://127.0.0.1:8766', template_version: 4, manifest_digest: 'digest-1', enabled: false,
  tools: [
    { remote_tool: 'drive_read', tool_id: 'drive_read', description: 'Đọc file', read_only_hint: true, bindable: true, reason: null },
    { remote_tool: 'drive_search', tool_id: 'drive_search', description: 'Tìm file', read_only_hint: true, bindable: true, reason: null },
    { remote_tool: 'drive_delete', tool_id: 'drive_delete', description: 'Xóa file', read_only_hint: false, bindable: false,
      reason: 'destructive_hint' },
  ],
};

function handler(url: string, init?: RequestInit) {
  if (url.endsWith('/api/v1/connectors')) return jsonResponse(LISTING);
  if (url.includes('/connectors/google-workspace/tools')) return jsonResponse(PREVIEW);
  if (url.includes('/connectors/google-workspace/enable') && init?.method === 'POST') {
    return jsonResponse({ connector_id: 'google-workspace', template_version: 5, enabled: true, tool_ids: ['drive_search'],
      removed_from_agents: [] });
  }
  if (url.includes('/connectors/servicedesk/disable') && init?.method === 'POST') {
    return jsonResponse({ connector_id: 'servicedesk', template_version: 5, enabled: false, tool_ids: ['ticket_lookup'],
      removed_from_agents: ['kb-researcher'] });
  }
  return undefined;
}

describe('ConnectionsView', () => {
  it('liệt kê danh mục, trạng thái và tool đã bật; cảnh báo tài khoản chung', async () => {
    stubFetch(handler);
    render(<ConnectionsView devUser={ADMIN} />);
    const list = await screen.findByRole('list', { name: 'Danh mục connector' });
    const desk = within(list).getByRole('region', { name: 'Bàn dịch vụ (fixture)' });
    expect(desk).toHaveTextContent('Đã kết nối');
    expect(desk).toHaveTextContent('Truy cập được');
    expect(desk).toHaveTextContent('ticket_lookup');
    expect(desk).toHaveTextContent('kb-researcher');
    const google = within(list).getByRole('region', { name: 'Google Drive và Sheets' });
    expect(google).toHaveTextContent('Chưa kết nối');
    expect(google).toHaveTextContent('Không truy cập được');
    expect(google).toHaveTextContent('Mức rủi ro: RX');
    expect(screen.getByRole('note')).toHaveTextContent('service account');
  });

  it('Kết nối: xem trước tool, bỏ chọn một tool, tool không bind được bị khóa, xác nhận gửi digest + version', async () => {
    const stub = stubFetch(handler);
    render(<ConnectionsView devUser={ADMIN} />);
    const google = await screen.findByRole('region', { name: 'Google Drive và Sheets' });
    fireEvent.click(within(google).getByRole('button', { name: 'Kết nối' }));
    const dialog = await screen.findByRole('dialog');
    const blocked = await within(dialog).findByRole('checkbox', { name: 'drive_delete' });
    expect(blocked).toBeDisabled();
    expect(dialog).toHaveTextContent('máy chủ khai tool có thể ghi/xóa dữ liệu');
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'drive_read' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xác nhận kết nối' }));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Đã lưu Template version 5.'));
    const [call] = stub.callsTo('/connectors/google-workspace/enable');
    expect(call.body).toEqual({ expected_template_version: 4, manifest_digest: 'digest-1', tools: ['drive_search'] });
    expect(call.headers['X-Dev-User']).toBe(ADMIN);
    expect(call.headers['Idempotency-Key']).toBeTruthy();
  });

  it('Ngắt kết nối: xác nhận rồi gửi expected_template_version', async () => {
    const stub = stubFetch(handler);
    render(<ConnectionsView devUser={ADMIN} />);
    const desk = await screen.findByRole('region', { name: 'Bàn dịch vụ (fixture)' });
    fireEvent.click(within(desk).getByRole('button', { name: 'Ngắt kết nối' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('gỡ chúng khỏi mọi agent');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Ngắt kết nối' }));
    await waitFor(() => expect(stub.callsTo('/connectors/servicedesk/disable')).toHaveLength(1));
    expect(stub.callsTo('/connectors/servicedesk/disable')[0].body).toEqual({ expected_template_version: 4 });
  });

  it('lỗi server khi bật hiện trong hộp thoại', async () => {
    stubFetch((url, init) => url.includes('/enable') ? errorResponse(409, 'conflict', 'Danh sách tool của server đã đổi')
      : handler(url, init));
    render(<ConnectionsView devUser={ADMIN} />);
    const google = await screen.findByRole('region', { name: 'Google Drive và Sheets' });
    fireEvent.click(within(google).getByRole('button', { name: 'Kết nối' }));
    const dialog = await screen.findByRole('dialog');
    await within(dialog).findByRole('checkbox', { name: 'drive_search' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xác nhận kết nối' }));
    expect(await within(dialog).findByText('Danh sách tool của server đã đổi')).toBeInTheDocument();
  });
});

function AccessProbe({ devUser }: { devUser: string }) {
  return <p>{useConnectionsAccess(devUser) ? 'có quyền' : 'không quyền'}</p>;
}

describe('quyền trang Kết nối', () => {
  it('useConnectionsAccess: 200 → hiện, 403 → ẩn', async () => {
    stubFetch(handler);
    const { unmount } = render(<AccessProbe devUser={ADMIN} />);
    expect(await screen.findByText('có quyền')).toBeInTheDocument();
    unmount();
    stubFetch((url) => url.includes('/connectors') ? errorResponse(403, 'forbidden', 'viewer_denied') : undefined);
    render(<AccessProbe devUser="user-b-desk-head" />);
    await waitFor(() => expect(screen.getByText('không quyền')).toBeInTheDocument());
  });

  it('Sidebar chỉ có "Kết nối" khi showConnections', () => {
    const props = {
      currentPage: 'workspace' as const, onSelectPage: vi.fn(), currentPersona: DEV_PERSONAS[ADMIN], onSelectPersona: vi.fn(),
      onLogout: vi.fn(), personas: DEV_PERSONAS, pendingTaskCount: 0, agents: [], conversations: [], conversationsLoading: false,
      conversationsError: null, onReloadConversations: vi.fn(), onNewConversation: vi.fn(), onSelectConversation: vi.fn(),
      isMobileOpen: false, onCloseMobile: vi.fn(),
    };
    const { rerender } = render(<MemoryRouter><Sidebar {...props} /></MemoryRouter>);
    expect(screen.queryByRole('button', { name: 'Kết nối' })).not.toBeInTheDocument();
    rerender(<MemoryRouter><Sidebar {...props} showConnections /></MemoryRouter>);
    fireEvent.click(screen.getByRole('button', { name: 'Kết nối' }));
    expect(props.onSelectPage).toHaveBeenCalledWith('connections');
  });
});
