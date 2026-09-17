import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import App from './App';

describe('Kết nối API', () => {
  it('hiển thị trạng thái chờ khi request chưa hoàn tất', () => {
    vi.stubGlobal('fetch', vi.fn(() => new Promise(() => {})));
    render(<App />);
    expect(screen.getByRole('status')).toHaveTextContent('Đang kiểm tra API');
  });

  it('hiển thị thành công khi API trả đúng health response', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(
      JSON.stringify({ status: 'ok', service: 'cai-api' }),
    )));
    render(<App />);
    expect(await screen.findByText('API sẵn sàng')).toBeVisible();
  });

  it('cho phép thử lại sau lỗi HTTP', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(null, { status: 503 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ status: 'ok', service: 'cai-api' })));
    vi.stubGlobal('fetch', fetchMock);
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: 'Thử lại' }));
    expect(await screen.findByText('API sẵn sàng')).toBeVisible();
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('không coi response sai contract là kết nối thành công', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ status: 'ok' }))));
    render(<App />);
    expect(await screen.findByText('Không kết nối được API')).toBeVisible();
  });
});
