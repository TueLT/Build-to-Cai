import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderWithToaster } from '../../test/renderWithToaster';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { AccountContext, type Account } from './accountContext';
import { SessionsSettings, describeDevice, formatDuration } from './SessionsSettings';

/** Dữ liệu tổng hợp theo contract `/api/v1/me/sessions` (Spec 112 §3, Spec 140 §9). */
const CHROME = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36';
const IPHONE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile/15E148 Safari/604.1';
const NOW = new Date().toISOString();
const HOUR_AGO = new Date(Date.now() - 3600_000).toISOString();
const LAPTOP = { session_id: `ses_${'a'.repeat(32)}`, current: true, auth_method: 'google', created_at: HOUR_AGO,
  last_seen_at: NOW, expires_at: NOW, user_agent: CHROME, ip_hint: '203.0.113.0/24' };
const PHONE = { session_id: `ses_${'b'.repeat(32)}`, current: false, auth_method: 'google', created_at: HOUR_AGO,
  last_seen_at: HOUR_AGO, expires_at: NOW, user_agent: IPHONE, ip_hint: null };

afterEach(() => vi.unstubAllGlobals());

function renderPage(onLogout = vi.fn()) {
  const account = { devUser: '', authMethod: 'google', googleEmail: 'manager@example.test', orgs: [], onLogout,
    persona: {} } as unknown as Account;
  renderWithToaster(<AccountContext.Provider value={account}><SessionsSettings /></AccountContext.Provider>);
  return onLogout;
}

describe('SessionsSettings (Spec 112 §4, ST-5)', () => {
  it('liệt kê thiết bị, đánh dấu thiết bị này, đăng xuất một thiết bị khác sau khi xác nhận', async () => {
    let items = [LAPTOP, PHONE];
    const stub = stubFetch((url, init) => {
      if (!url.includes('/api/v1/me/sessions')) return undefined;
      if (init?.method === 'DELETE') { items = [LAPTOP]; return new Response(null, { status: 204 }); }
      return jsonResponse({ items, idle_timeout_seconds: 86400 });
    });
    renderPage();
    const list = await screen.findByRole('list', { name: 'Danh sách phiên đăng nhập' });
    expect(screen.getByText(/Phiên không dùng quá 1 ngày/)).toBeTruthy();
    const laptop = within(list).getByRole('listitem', { name: 'Chrome trên Windows (Thiết bị này)' });
    expect(within(laptop).getByText('Đang dùng')).toBeTruthy();
    expect(within(laptop).getByText(/mạng 203\.0\.113\.0\/24/)).toBeTruthy();
    const phone = within(list).getByRole('listitem', { name: 'Safari trên iOS' });
    expect(within(phone).getByText(/Dùng lần cuối/)).toBeTruthy();

    fireEvent.click(within(phone).getByRole('button', { name: 'Đăng xuất Safari trên iOS' }));
    const dialog = await screen.findByRole('dialog', { name: 'Đăng xuất thiết bị này?' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Đăng xuất' }));
    expect(await screen.findByText('Đã đăng xuất thiết bị đó.')).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole('listitem', { name: 'Safari trên iOS' })).toBeNull());
    const [revoke] = stub.callsTo(`/me/sessions/${PHONE.session_id}`);
    expect(revoke.method).toBe('DELETE');
    expect(screen.queryByRole('button', { name: 'Đăng xuất mọi thiết bị khác' })).toBeNull();
  });

  it('đăng xuất mọi thiết bị khác báo số thiết bị', async () => {
    const stub = stubFetch((url) => {
      if (url.includes('/me/sessions/revoke-others')) return jsonResponse({ revoked: 1 });
      if (url.includes('/api/v1/me/sessions')) return jsonResponse({ items: [LAPTOP, PHONE], idle_timeout_seconds: 3600 });
      return undefined;
    });
    renderPage();
    expect(await screen.findByText(/Phiên không dùng quá 1 giờ/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Đăng xuất mọi thiết bị khác' }));
    const dialog = await screen.findByRole('dialog', { name: 'Đăng xuất mọi thiết bị khác?' });
    expect(within(dialog).getByText(/1 thiết bị khác sẽ phải đăng nhập lại/)).toBeTruthy();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Đăng xuất' }));
    expect(await screen.findByText('Đã đăng xuất 1 thiết bị khác.')).toBeTruthy();
    expect(stub.callsTo('/me/sessions/revoke-others')[0].method).toBe('POST');
  });

  it('đăng xuất thiết bị này thì về màn đăng nhập', async () => {
    stubFetch((url, init) => {
      if (!url.includes('/api/v1/me/sessions')) return undefined;
      if (init?.method === 'DELETE') return new Response(null, { status: 204 });
      return jsonResponse({ items: [LAPTOP], idle_timeout_seconds: 86400 });
    });
    const onLogout = renderPage();
    const laptop = await screen.findByRole('listitem', { name: 'Chrome trên Windows (Thiết bị này)' });
    fireEvent.click(within(laptop).getByRole('button', { name: 'Đăng xuất Chrome trên Windows' }));
    const dialog = await screen.findByRole('dialog', { name: 'Đăng xuất khỏi trình duyệt này?' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Đăng xuất' }));
    await waitFor(() => expect(onLogout).toHaveBeenCalled());
  });

  it('phiên vừa hết hiệu lực ở nơi khác thì tải lại danh sách thay vì báo lỗi', async () => {
    let calls = 0;
    stubFetch((url, init) => {
      if (!url.includes('/api/v1/me/sessions')) return undefined;
      if (init?.method === 'DELETE') return errorResponse(404, 'session_not_found', 'Không tìm thấy phiên đăng nhập này.');
      calls += 1;
      return jsonResponse({ items: calls === 1 ? [LAPTOP, PHONE] : [LAPTOP], idle_timeout_seconds: 86400 });
    });
    renderPage();
    const phone = await screen.findByRole('listitem', { name: 'Safari trên iOS' });
    fireEvent.click(within(phone).getByRole('button', { name: 'Đăng xuất Safari trên iOS' }));
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Đăng xuất' }));
    await waitFor(() => expect(screen.queryByRole('listitem', { name: 'Safari trên iOS' })).toBeNull());
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('lỗi tải hiện banner có thử lại', async () => {
    stubFetch((url) => url.includes('/api/v1/me/sessions') ? errorResponse(500, 'internal_error', 'boom') : undefined);
    renderPage();
    expect(await screen.findByRole('button', { name: 'Tải lại' })).toBeTruthy();
  });
});

describe('describeDevice / formatDuration', () => {
  it('đọc trình duyệt và hệ điều hành từ User-Agent', () => {
    expect(describeDevice(CHROME)).toEqual({ browser: 'Chrome', os: 'Windows', mobile: false });
    expect(describeDevice(IPHONE)).toEqual({ browser: 'Safari', os: 'iOS', mobile: true });
    expect(describeDevice('Mozilla/5.0 (X11; Linux x86_64) Gecko/20100101 Firefox/131.0'))
      .toEqual({ browser: 'Firefox', os: 'Linux', mobile: false });
    expect(describeDevice(null)).toEqual({ browser: null, os: null, mobile: false });
  });

  it('chọn đơn vị lớn nhất chia hết', () => {
    expect(formatDuration(86400, 'en')).toBe('1 day');
    expect(formatDuration(7200, 'en')).toBe('2 hours');
    expect(formatDuration(900, 'en')).toBe('15 minutes');
  });
});
