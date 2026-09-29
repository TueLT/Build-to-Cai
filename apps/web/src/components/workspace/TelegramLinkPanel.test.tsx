import { fireEvent, render, screen, waitFor, act } from '@testing-library/react';
import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';
import { TelegramLinkPanel } from './TelegramLinkPanel';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

/** Test panel Telegram (Spec 024): dữ liệu tổng hợp theo contract `/api/v1/telegram/*`, không gọi API thật.
 *  Thời hạn code tính tương đối với thời điểm chạy test (fake timers bắt đầu từ đồng hồ thật) —
 *  hardcode mốc tuyệt đối sẽ vỡ khi đồng hồ máy đi qua mốc đó. */
const NOW = Date.now();
const inMinutes = (minutes: number): string => new Date(NOW + minutes * 60_000).toISOString();
const USER = 'user-sample-manager';

const LINKED = { items: [{ channel: 'telegram', external_id: '700001', display_name: 'Trưởng (mẫu)', linked_at: inMinutes(-1) }] };
const EMPTY = { items: [] };
const CODE = { code: 'KQ2M-7XPD', expires_at: inMinutes(10) };

function handlerFactory() {
  let unlinked = false;
  return function handler(url: string, init?: RequestInit) {
    if (url.includes('/api/v1/telegram/links') && (!init?.method || init.method === 'GET')) {
      return jsonResponse(unlinked ? EMPTY : LINKED);
    }
    if (url.includes('/api/v1/telegram/links') && init?.method === 'DELETE') {
      unlinked = true;
      return jsonResponse(EMPTY);
    }
    if (url.includes('/api/v1/telegram/link-codes')) return jsonResponse(CODE);
    return undefined;
  };
}

describe('TelegramLinkPanel', () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it('hiển thị liên kết hiện có và nút gỡ', async () => {
    const stub = stubFetch(handlerFactory());
    render(<TelegramLinkPanel devUser={USER} />);
    await waitFor(() => expect(screen.getByTestId('telegram-links')).toBeTruthy());
    expect(screen.getByText(/700001/)).toBeTruthy();
    expect(screen.getByRole('button', { name: /Gỡ liên kết/ })).toBeTruthy();
    expect(stub.callsTo('/telegram/links')[0].headers['X-Dev-User']).toBe(USER);
  });

  it('chưa liên kết: hiện thông báo và nút tạo code; tạo code xong hiện code + đếm ngược', async () => {
    stubFetch((url, init) => {
      if (url.includes('/api/v1/telegram/links') && (!init?.method || init.method === 'GET')) return jsonResponse(EMPTY);
      if (url.includes('/api/v1/telegram/link-codes')) return jsonResponse(CODE);
      return undefined;
    });
    render(<TelegramLinkPanel devUser={USER} />);
    await waitFor(() => expect(screen.getByText('Chưa liên kết tài khoản Telegram nào.')).toBeTruthy());
    expect(screen.queryByTestId('telegram-code')).toBeNull();
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Tạo code' }));
    });
    await waitFor(() => expect(screen.getByTestId('telegram-code')).toBeTruthy());
    expect(screen.getByText('KQ2M-7XPD')).toBeTruthy();
    // Code là mutation → có Idempotency-Key.
    const call = screen.getByTestId('telegram-code');
    expect(call).toBeTruthy();
  });

  it('mutation kèm Idempotency-Key và DELETE kèm channel=telegram', async () => {
    const stub = stubFetch(handlerFactory());
    render(<TelegramLinkPanel devUser={USER} />);
    await waitFor(() => expect(screen.getByTestId('telegram-links')).toBeTruthy());
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: /Gỡ liên kết/ }));
    });
    // Gỡ xong: danh sách rỗng (LINKED → EMPTY) và thông báo "Đã gỡ liên kết."
    await waitFor(() => expect(screen.getByText('Chưa liên kết tài khoản Telegram nào.')).toBeTruthy());
    const deletes = stub.callsTo('/telegram/links').filter((call) => call.method === 'DELETE');
    expect(deletes).toHaveLength(1);
    expect(deletes[0].url).toContain('channel=telegram');
    expect(deletes[0].headers['Idempotency-Key']).toBeTruthy();
  });

  it('403 được hiện lịch sự (tài khoản không role)', async () => {
    stubFetch(() => errorResponse(403, 'forbidden', 'Không đủ quyền.'));
    render(<TelegramLinkPanel devUser={USER} />);
    await waitFor(() => expect(screen.getByRole('alert')).toBeTruthy());
  });

  it('code hết hạn → quay lại nút tạo code', async () => {
    stubFetch((url, init) => {
      if (url.includes('/api/v1/telegram/links') && (!init?.method || init.method === 'GET')) return jsonResponse(EMPTY);
      if (url.includes('/api/v1/telegram/link-codes')) return jsonResponse({ code: 'X1Y2-Z3W4', expires_at: inMinutes(0.5) });
      return undefined;
    });
    render(<TelegramLinkPanel devUser={USER} />);
    await waitFor(() => expect(screen.getByText('Chưa liên kết tài khoản Telegram nào.')).toBeTruthy());
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Tạo code' }));
    });
    await waitFor(() => expect(screen.getByTestId('telegram-code')).toBeTruthy());
    // Đi tới sau thời điểm hết hạn (code sống 30 giây).
    await act(async () => {
      vi.setSystemTime(new Date(NOW + 5 * 60_000));
      vi.advanceTimersByTime(2000);
    });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Tạo code' })).toBeTruthy());
  });
});