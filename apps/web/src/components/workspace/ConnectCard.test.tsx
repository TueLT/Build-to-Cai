import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ConnectionNeeded, RunActivityItem } from '../../api/client';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { ConnectCards, connectionNeeds } from './ConnectCard';
import { CONNECT_WINDOW, OAUTH_RETURN_MESSAGE, relayOAuthReturn } from './connectWindow';

/** Dữ liệu tổng hợp theo contract `GET /runs/{id}/activity` và `/connectors/…/accounts` (Spec 137); không phải dữ liệu thật. */
const ME = 'user-a-head';
const T0 = '2026-10-21T08:00:00Z';

function step(id: string, need: ConnectionNeeded | null, kind: RunActivityItem['kind'] = 'tool_call'): RunActivityItem {
  return { step_id: id, run_id: 'run-child', agent_ref: 'kb-researcher', kind, status: need ? 'error' : 'ok',
    tool_id: 'drive_search', started_at: T0, connection_needed: need } as RunActivityItem;
}
const PERSONAL: ConnectionNeeded = { connector_id: 'notes-personal', connector_name: 'Sổ ghi chú', account: 'user',
  reason: 'not_connected' };
const ORG: ConnectionNeeded = { connector_id: 'notes', connector_name: 'Sổ ghi chú (tổ chức)', account: 'org',
  reason: 'reauth_required' };
const ACCOUNT = { account_id: 'a'.repeat(16), label: 'chu-shop@example.test', default: true, status: 'connected',
  health: 'ok', legacy: false, write_access: true, scopes: [], missing_scopes: [] };

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('connectionNeeds', () => {
  it('một thẻ cho mỗi connector theo loại tài khoản, lần gần nhất; bỏ dòng không phải lời gọi tool', () => {
    const later = { ...PERSONAL, reason: 'reauth_required' as const };
    expect(connectionNeeds([step('1', PERSONAL), step('2', null), step('3', ORG), step('4', later),
      step('5', ORG, 'model_step')])).toEqual([ORG, later]);
  });
});

describe('ConnectCards — thẻ Kết nối trong hội thoại (Spec 137)', () => {
  it('tài khoản riêng: chỉ người yêu cầu thấy; Kết nối mở cửa sổ đăng nhập, xong thì "Làm tiếp"', async () => {
    let linked = false;
    const fetchStub = stubFetch((url, init) => {
      if (url.endsWith('/connectors/my/notes-personal/accounts')) {
        return jsonResponse({ connector_id: 'notes-personal', accounts: linked ? [ACCOUNT] : [], health: linked ? 'ok' : null });
      }
      if (url.endsWith('/connectors/my/notes-personal/account-link') && init?.method === 'POST') {
        return jsonResponse({ connector_id: 'notes-personal', authorization_url: 'https://notes.example.test/consent' });
      }
      return undefined;
    });
    const popup = { closed: false } as Window;
    const open = vi.spyOn(window, 'open').mockReturnValue(popup);
    const onContinue = vi.fn();
    const { rerender } = render(<ConnectCards items={[step('1', PERSONAL)]} devUser="someone-else" requester={ME}
      onContinue={onContinue} />);
    expect(screen.queryByTestId('connect-card')).toBeNull();
    rerender(<ConnectCards items={[step('1', PERSONAL)]} devUser={ME} requester={ME} onContinue={onContinue} />);
    const card = await screen.findByRole('region', { name: 'Cần kết nối Sổ ghi chú để làm tiếp' });
    expect(card.textContent).toContain('tài khoản Sổ ghi chú của chính bạn');
    fireEvent.click(screen.getByRole('button', { name: 'Kết nối' }));
    await screen.findByText('Đang chờ bạn đăng nhập ở cửa sổ mới…');
    expect(open).toHaveBeenCalledWith('https://notes.example.test/consent', CONNECT_WINDOW, expect.any(String));
    expect(fetchStub.callsTo('/account-link')[0].body).toBeNull(); // thêm tài khoản: không chỉ định tài khoản

    // Trang Kết nối trong cửa sổ con gửi kết quả về.
    linked = true;
    act(() => {
      window.dispatchEvent(new MessageEvent('message', { origin: window.location.origin,
        data: { type: OAUTH_RETURN_MESSAGE, connector: 'notes-personal', result: 'connected', reason: null } }));
    });
    await screen.findByRole('region', { name: 'Đã kết nối Sổ ghi chú' });
    expect(screen.getByText('Agent dùng chu-shop@example.test từ lần nhắn tới.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Làm tiếp' }));
    expect(onContinue).toHaveBeenCalledWith('Mình đã kết nối Sổ ghi chú, làm tiếp việc vừa rồi nhé.');
    expect((screen.getByRole('button', { name: 'Làm tiếp' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('đã kết nối từ trước (lượt cũ) thì không có thẻ', async () => {
    const fetchStub = stubFetch((url) => (url.endsWith('/connectors/my/notes-personal/accounts')
      ? jsonResponse({ connector_id: 'notes-personal', accounts: [ACCOUNT], health: 'ok' }) : undefined));
    const { container } = render(<ConnectCards items={[step('1', PERSONAL)]} devUser={ME} requester={ME} />);
    await waitFor(() => expect(fetchStub.calls.length).toBe(1));
    expect(container.querySelector('[data-testid="connect-card"]')).toBeNull();
  });

  it('tài khoản tổ chức, không phải admin: câu nhờ admin, không có nút', async () => {
    stubFetch((url) => (url.endsWith('/connectors/notes/accounts')
      ? errorResponse(403, 'forbidden', 'cần quyền admin') : undefined));
    render(<ConnectCards items={[step('1', ORG)]} devUser={ME} requester={ME} />);
    const card = await screen.findByRole('region', { name: 'Kết nối Sổ ghi chú (tổ chức) đã hết hạn' });
    expect(card.textContent).toContain('Admin của tổ chức cần kết nối Sổ ghi chú (tổ chức) ở Cài đặt › Kết nối');
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('admin: kết nối lại đúng tài khoản mặc định; trình duyệt chặn cửa sổ con thì đi thẳng trong tab', async () => {
    const expired = { ...ACCOUNT, health: 'reauth_required', status: 'reauth_required', action: 'reconnect' };
    const fetchStub = stubFetch((url, init) => {
      if (url.endsWith('/connectors/notes/accounts')) return jsonResponse({ connector_id: 'notes', accounts: [expired],
        health: 'reauth_required' });
      if (url.endsWith('/connectors/notes/account-link') && init?.method === 'POST') {
        return jsonResponse({ connector_id: 'notes', authorization_url: 'https://notes.example.test/again' });
      }
      return undefined;
    });
    vi.spyOn(window, 'open').mockReturnValue(null);
    const navigate = vi.fn();
    render(<ConnectCards items={[step('1', ORG)]} devUser="user-b-admin" requester={ME} navigateExternal={navigate} />);
    const card = await screen.findByRole('region', { name: 'Kết nối Sổ ghi chú (tổ chức) đã hết hạn' });
    expect(card.textContent).toContain('tài khoản Sổ ghi chú (tổ chức) chung của tổ chức');
    fireEvent.click(screen.getByRole('button', { name: 'Kết nối lại' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('https://notes.example.test/again'));
    expect(fetchStub.callsTo('/account-link')[0].body).toEqual({ account_id: ACCOUNT.account_id });
  });

  // Chờ dài hơn mặc định 3 giây: chạy cả bộ song song, lượt đầu dựng thẻ đo được tới 3,05 giây.
  const SLOW = { timeout: 10_000 };

  it('đăng nhập bị từ chối: thẻ giữ nút và nói lý do', async () => {
    stubFetch((url, init) => {
      if (url.endsWith('/connectors/my/notes-personal/accounts')) return jsonResponse({ connector_id: 'notes-personal',
        accounts: [], health: null });
      if (url.endsWith('/account-link') && init?.method === 'POST') {
        return jsonResponse({ connector_id: 'notes-personal', authorization_url: 'https://notes.example.test/consent' });
      }
      return undefined;
    });
    vi.spyOn(window, 'open').mockReturnValue({ closed: false } as Window);
    render(<ConnectCards items={[step('1', PERSONAL)]} devUser={ME} requester={ME} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Kết nối' }, SLOW));
    await screen.findByText('Đang chờ bạn đăng nhập ở cửa sổ mới…', undefined, SLOW);
    act(() => {
      // Tin từ origin khác bị bỏ qua.
      window.dispatchEvent(new MessageEvent('message', { origin: 'https://evil.example.test',
        data: { type: OAUTH_RETURN_MESSAGE, connector: 'notes-personal', result: 'connected', reason: null } }));
    });
    expect(screen.getByText('Đang chờ bạn đăng nhập ở cửa sổ mới…')).toBeTruthy();
    act(() => {
      window.dispatchEvent(new MessageEvent('message', { origin: window.location.origin,
        data: { type: OAUTH_RETURN_MESSAGE, connector: 'notes-personal', result: 'denied', reason: null } }));
    });
    await screen.findByText('Chưa kết nối: quyền truy cập bị từ chối ở màn đăng nhập.', undefined, SLOW);
    expect((screen.getByRole('button', { name: 'Kết nối' }) as HTMLButtonElement).disabled).toBe(false);
  }, 20_000);
});

describe('relayOAuthReturn', () => {
  it('chỉ chạy trong cửa sổ đăng nhập của thẻ: gửi kết quả cho cửa sổ mở nó rồi đóng', () => {
    const post = vi.fn();
    const close = vi.spyOn(window, 'close').mockImplementation(() => {});
    const returned = { connector: 'notes', result: 'connected', reason: null };
    expect(relayOAuthReturn(returned)).toBe(false);
    const original = Object.getOwnPropertyDescriptor(window, 'opener');
    Object.defineProperty(window, 'opener', { value: { postMessage: post }, configurable: true });
    try {
      expect(relayOAuthReturn(returned)).toBe(false); // có cửa sổ mở nhưng không phải cửa sổ của thẻ
      window.name = CONNECT_WINDOW;
      expect(relayOAuthReturn(returned)).toBe(true);
      expect(post).toHaveBeenCalledWith({ type: OAUTH_RETURN_MESSAGE, ...returned }, window.location.origin);
      expect(close).toHaveBeenCalled();
    } finally {
      window.name = '';
      if (original) Object.defineProperty(window, 'opener', original);
      else delete (window as { opener?: unknown }).opener;
    }
  });
});
