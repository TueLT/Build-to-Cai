import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { CalendarChainNotice } from './CalendarChainNotice';
import { TOAST_DURATION_MS } from '../common/Toaster';
import { jsonResponse, stubFetch } from '../../test/apiStub';

/** Spec 057 (sửa 06/10/2026): kết quả bước kết nối Google Calendar nối tiếp đăng nhập. Dữ liệu tổng hợp. */
const USER = 'user-real-1';
const EMAIL = 'nguoi-dung@example.test';

function Search() {
  const location = useLocation();
  return <p data-testid="search">{location.search}</p>;
}

function renderAt(entry: string, navigateExternal = vi.fn()) {
  render(
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route path="*" element={(
          <>
            <CalendarChainNotice devUser={USER} googleEmail={EMAIL} navigateExternal={navigateExternal} />
            <Search />
          </>
        )} />
      </Routes>
    </MemoryRouter>,
  );
  return navigateExternal;
}

describe('CalendarChainNotice', () => {
  it('calendar=skipped: nhắc chưa kết nối, nút Kết nối mở lại màn đồng ý; tham số bị xóa khỏi URL', async () => {
    const url = 'http://127.0.0.1:8766/oauth/fake-consent?state=s1&login_hint=x';
    const stub = stubFetch((requested, init) => requested.includes('/connectors/my/google-personal/account-link')
      && init?.method === 'POST' ? jsonResponse({ connector_id: 'google-personal', authorization_url: url }) : undefined);
    const navigate = renderAt('/conversations?tab=a&calendar=skipped&connector=google-personal');
    expect(screen.getByRole('alert')).toHaveTextContent('Chưa kết nối Google Calendar — agent không đặt lịch họp được cho bạn');
    await waitFor(() => expect(screen.getByTestId('search')).toHaveTextContent('?tab=a'));
    expect(screen.getByTestId('search').textContent).toBe('?tab=a');
    fireEvent.click(screen.getByRole('button', { name: 'Kết nối' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith(url));
    expect(stub.callsTo('/connectors/my/google-personal/account-link')[0].headers['X-Dev-User']).toBe(USER);
  });

  it('calendar=error&reason=account_mismatch: báo đã chọn tài khoản khác tài khoản đăng nhập', () => {
    renderAt('/workspace?calendar=error&connector=google-personal&reason=account_mismatch');
    expect(screen.getByRole('alert')).toHaveTextContent(
      `Bạn đã chọn tài khoản Google khác với tài khoản đăng nhập (${EMAIL}). Hãy chọn đúng tài khoản.`);
    expect(screen.getByRole('button', { name: 'Kết nối' })).toBeInTheDocument();
  });

  it('calendar=connected: báo thành công, đóng được; không có tham số thì không hiện gì', () => {
    renderAt('/workspace?calendar=connected&connector=google-personal');
    expect(screen.getByRole('status')).toHaveTextContent('Đã kết nối Google Calendar.');
    expect(screen.queryByRole('button', { name: 'Kết nối' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Đóng' }));
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('calendar=connected tự đóng như toast; báo lỗi ở lại tới khi người dùng xử lý', () => {
    vi.useFakeTimers();
    try {
      renderAt('/workspace?calendar=connected&connector=google-personal');
      renderAt('/workspace?calendar=error&connector=google-personal&reason=token_exchange_failed');
      act(() => { vi.advanceTimersByTime(TOAST_DURATION_MS - 100); });
      expect(screen.getByRole('status')).toHaveTextContent('Đã kết nối Google Calendar.');
      act(() => { vi.advanceTimersByTime(200); });
      expect(screen.queryByRole('status')).not.toBeInTheDocument();
      expect(screen.getByRole('alert')).toHaveTextContent('token_exchange_failed');
    } finally {
      vi.useRealTimers();
    }
  });

  it('không có tham số calendar: không hiện gì', () => {
    renderAt('/workspace');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });
});
