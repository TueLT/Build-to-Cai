import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { MANAGER } from '../../test/fixtures';
import { NotificationLink } from './NotificationLink';

/** Thông báo tổng hợp theo contract `NotificationView`; không phải dữ liệu thật. */
const NOTIFICATION = {
  notification_id: 'ntf:finished:run-1', kind: 'request.finished', target_ref: 'cnv-1', summary: 'Trợ lý: xong (tổng hợp)',
  category: 'task_results', sequence: 3, created_at: '2026-10-22T06:00:00Z', read_at: '2026-10-22T06:05:00Z',
};

function renderLink(path: string, onOpen = vi.fn(), onDone = vi.fn()) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/notifications/:notificationId" element={<NotificationLink devUser={MANAGER} onOpen={onOpen} onDone={onDone} />} />
      </Routes>
    </MemoryRouter>,
  );
  return { onOpen, onDone };
}

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe('link mở thông báo từ push/email (Spec 168)', () => {
  it('đánh dấu đọc rồi rời link và mở đúng chỗ như bấm trong chuông', async () => {
    const stub = stubFetch((url, init) => (url.endsWith('/notifications/ntf%3Afinished%3Arun-1/read') && init?.method === 'POST'
      ? jsonResponse(NOTIFICATION) : undefined));
    const { onOpen, onDone } = renderLink(`/notifications/${encodeURIComponent(NOTIFICATION.notification_id)}`);
    await waitFor(() => expect(onOpen).toHaveBeenCalledWith(NOTIFICATION));
    expect(onDone).toHaveBeenCalledTimes(1);
    expect(stub.calls[0].headers['Idempotency-Key']).toBeTruthy();
  });

  it('thông báo không thuộc người này/space này: trang không tìm thấy, không mở gì', async () => {
    stubFetch(() => errorResponse(404, 'not_found', 'Không có'));
    const { onOpen } = renderLink('/notifications/ntf-khac');
    expect(await screen.findByText('Không tìm thấy trang này')).toBeInTheDocument();
    expect(onOpen).not.toHaveBeenCalled();
  });
});
