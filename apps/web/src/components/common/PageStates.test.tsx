import { act, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ErrorBoundary, NoAccessPage, NotFoundPage, OfflineBanner } from './PageStates';

/** Spec 140 §2 (D11, D20): trạng thái cả trang. */
afterEach(() => vi.restoreAllMocks());

let shouldThrow = true;
function Boom() {
  if (shouldThrow) throw new Error('vẽ lỗi');
  return <p>Đã hiện lại</p>;
}

describe('PageStates', () => {
  it('lỗi khi vẽ: trang lỗi có "Thử lại", không trắng màn hình; thử lại sau khi hết lỗi thì hiện nội dung', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    shouldThrow = true;
    render(<ErrorBoundary><Boom /></ErrorBoundary>);
    expect(screen.getByRole('heading', { name: 'Phần này đang gặp lỗi' })).toBeInTheDocument();
    shouldThrow = false;
    fireEvent.click(screen.getByRole('button', { name: 'Thử lại' }));
    expect(screen.getByText('Đã hiện lại')).toBeInTheDocument();
  });

  it('đổi resetKey (đổi URL) thì tự thử lại', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    shouldThrow = true;
    const { rerender } = render(<ErrorBoundary resetKey="/a"><Boom /></ErrorBoundary>);
    expect(screen.getByRole('alert')).toBeInTheDocument();
    shouldThrow = false;
    rerender(<ErrorBoundary resetKey="/b"><Boom /></ErrorBoundary>);
    expect(screen.getByText('Đã hiện lại')).toBeInTheDocument();
  });

  it('404 và chưa có quyền có đường về Trang chính', () => {
    render(<MemoryRouter><NotFoundPage /><NoAccessPage /></MemoryRouter>);
    expect(screen.getByRole('heading', { name: 'Không tìm thấy trang này' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Bạn chưa có quyền xem trang này' })).toBeInTheDocument();
    for (const link of screen.getAllByRole('link', { name: 'Về Trang chính' })) expect(link).toHaveAttribute('href', '/workspace');
  });

  it('mất mạng hiện dải báo, có mạng lại thì ẩn', () => {
    const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);
    render(<OfflineBanner />);
    expect(screen.getByRole('status')).toHaveTextContent('Mất kết nối mạng');
    online.mockReturnValue(true);
    act(() => { window.dispatchEvent(new Event('online')); });
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });
});
