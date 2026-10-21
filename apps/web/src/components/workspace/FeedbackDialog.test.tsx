import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../../api/client';
import { BUILD } from '../../lib/buildInfo';
import { FeedbackDialog } from './FeedbackDialog';

const submitFeedback = vi.fn();
vi.mock('../../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/client')>()),
  submitFeedback: (...args: unknown[]) => submitFeedback(...args),
}));

/** Spec 140 §7 (check E6): góp ý gửi loại, nội dung, trang đang mở và phiên bản; quá giới hạn ngày thì báo trong hộp thoại. */
function renderDialog(onClose = vi.fn()) {
  render(
    <MemoryRouter initialEntries={['/tasks?tab=mine']}>
      <FeedbackDialog open onClose={onClose} devUser="user-a" />
    </MemoryRouter>,
  );
  return onClose;
}

// Khối có ngoặc: hook trả về hàm thì Vitest coi là teardown và gọi lại mock sau test.
beforeEach(() => { submitFeedback.mockReset(); });

describe('FeedbackDialog', () => {
  it('gửi loại, nội dung đã bỏ khoảng trắng, trang (không query) và phiên bản', async () => {
    submitFeedback.mockResolvedValue({ feedback_id: 'fbk_1', created_at: '2026-10-21T10:00:00Z' });
    const onClose = renderDialog();
    const send = screen.getByRole('button', { name: 'Gửi góp ý' });
    expect(send).toBeDisabled();
    fireEvent.click(screen.getByRole('radio', { name: 'Báo lỗi' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Nội dung' }), { target: { value: '  Nút tải về không chạy  ' } });
    expect(screen.getByText(`Gửi kèm trang /tasks và phiên bản ${BUILD.sha}.`)).toBeInTheDocument();
    fireEvent.click(send);
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(submitFeedback).toHaveBeenCalledWith(
      { category: 'bug', message: 'Nút tải về không chạy', page_path: '/tasks', app_version: BUILD.sha }, { devUser: 'user-a' });
  });

  it('quá giới hạn ngày: báo ngay trong hộp thoại, không đóng', async () => {
    submitFeedback.mockRejectedValue(new ApiError(429, { code: 'feedback_rate_limited', message: 'quá giới hạn' }));
    const onClose = renderDialog();
    fireEvent.change(screen.getByRole('textbox', { name: 'Nội dung' }), { target: { value: 'Ý tưởng' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gửi góp ý' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Hôm nay bạn đã gửi nhiều góp ý.');
    expect(onClose).not.toHaveBeenCalled();
  });
});
