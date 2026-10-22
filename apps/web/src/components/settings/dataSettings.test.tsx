import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithToaster } from '../../test/renderWithToaster';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { formatDateTime } from '../../lib/locale';
import { DataSettings } from './DataSettings';

/** Dữ liệu tổng hợp theo contract `/api/v1/org/exports` (Spec 113); không phải dữ liệu thật. */
const ADMIN = 'user-sample-admin';
const T0 = '2026-10-22T08:00:00Z';
const T1 = '2026-10-29T08:00:00Z';
const ID = `exp_${'a'.repeat(32)}`;
const OLD = `exp_${'b'.repeat(32)}`;
const base = { export_id: ID, requested_by: ADMIN, created_at: T0, finished_at: null, size_bytes: null, download_url: null,
  expires_at: null, error_code: null };
const READY = { ...base, status: 'ready', finished_at: T0, size_bytes: 3 * 1024 * 1024, expires_at: T1,
  download_url: `/api/v1/org/exports/${ID}/download` };
const EXPIRED = { ...base, export_id: OLD, status: 'expired', created_at: '2026-10-01T08:00:00Z', expires_at: '2026-10-08T08:00:00Z' };

beforeEach(() => {
  vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:export'), revokeObjectURL: vi.fn() }));
});
afterEach(() => vi.unstubAllGlobals());

describe('DataSettings (Spec 113)', () => {
  it('tạo bản xuất, chờ tới khi sẵn sàng rồi tải về', async () => {
    let state: Record<string, unknown>[] = [EXPIRED];
    const stub = stubFetch((url, init) => {
      if (url.endsWith(`/org/exports/${ID}/download`)) {
        return new Response('PK', { status: 200, headers: {
          'content-type': 'application/zip', 'content-disposition': `attachment; filename="cai-export-org-sample-20261022.zip"` } });
      }
      if (!url.endsWith('/api/v1/org/exports')) return undefined;
      if (init?.method === 'POST') {
        state = [{ ...base, status: 'queued' }, EXPIRED];
        return jsonResponse({ export_id: ID, status: 'queued' }, 202);
      }
      return jsonResponse({ items: state });
    });
    renderWithToaster(<DataSettings devUser={ADMIN} />);
    const list = await screen.findByRole('list', { name: 'Các bản xuất gần đây' });
    expect(within(list).getByText('Đã hết hạn')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Tạo bản xuất' }));
    expect(await screen.findByText(/Đã bắt đầu tạo bản xuất/)).toBeTruthy();
    const [post] = stub.callsTo('/org/exports').filter((call) => call.method === 'POST');
    expect(post.headers['Idempotency-Key']).toBeTruthy();
    expect(await screen.findByRole('button', { name: 'Đang tạo bản xuất…' })).toBeDisabled();
    expect(screen.getByText('Đang chờ')).toBeTruthy();

    // Worker xong: lần đọc lại kế tiếp (poll) thấy bản `ready`.
    state = [READY, EXPIRED];
    const row = await screen.findByRole('listitem', { name: formatDateTime(T0) }, { timeout: 6000 });
    await within(row).findByText('Sẵn sàng', undefined, { timeout: 6000 });
    expect(row).toHaveTextContent('3.0 MB');
    expect(row).toHaveTextContent(formatDateTime(T1));
    expect(screen.getByRole('button', { name: 'Tạo bản xuất' })).toBeEnabled();

    fireEvent.click(within(row).getByRole('button', { name: 'Tải về' }));
    await waitFor(() => expect(stub.callsTo(`/org/exports/${ID}/download`)).toHaveLength(1));
    expect(URL.createObjectURL).toHaveBeenCalled();
  }, 15000);

  it('bản xuất hết hạn giữa chừng: báo rõ và đọc lại danh sách', async () => {
    let state: Record<string, unknown>[] = [READY];
    const stub = stubFetch((url) => {
      if (url.endsWith('/download')) {
        state = [{ ...READY, status: 'expired', download_url: null }];
        return errorResponse(410, 'export_expired', 'Bản xuất đã hết hạn.');
      }
      if (url.endsWith('/api/v1/org/exports')) return jsonResponse({ items: state });
      return undefined;
    });
    renderWithToaster(<DataSettings devUser={ADMIN} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tải về' }));
    expect(await screen.findByText(/Bản xuất này đã hết hạn và đã bị xóa/)).toBeTruthy();
    await waitFor(() => expect(stub.callsTo('/api/v1/org/exports').length).toBeGreaterThanOrEqual(2));
    expect(await screen.findByText('Đã hết hạn')).toBeTruthy();
  });

  it('bản xuất lỗi thì nói tạo bản mới; chưa có bản nào thì có câu trống', async () => {
    stubFetch((url) => url.endsWith('/api/v1/org/exports')
      ? jsonResponse({ items: [{ ...base, status: 'failed', error_code: 'export_failed' }] }) : undefined);
    renderWithToaster(<DataSettings devUser={ADMIN} />);
    expect(await screen.findByText('Lỗi')).toBeTruthy();
    expect(screen.getByText(/không tạo được file, hãy tạo bản mới/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Tải về' })).toBeNull();
  });

  it('chưa có bản xuất nào', async () => {
    stubFetch((url) => url.endsWith('/api/v1/org/exports') ? jsonResponse({ items: [] }) : undefined);
    renderWithToaster(<DataSettings devUser={ADMIN} />);
    expect(await screen.findByText('Chưa có bản xuất nào.')).toBeTruthy();
    expect(screen.getByText(/không chứa khóa API, mã đăng nhập hay mật khẩu/)).toBeTruthy();
  });
});

describe('Xóa tổ chức (Spec 113 §3)', () => {
  const NAME = 'Trường Mẫu';
  const NONE = { status: 'none', scheduled_for: null, requested_by: null, requested_by_name: null, requested_at: null,
    org_name: NAME, grace_days: 14 };
  const SCHEDULED = { ...NONE, status: 'scheduled', scheduled_for: '2026-11-05T08:00:00Z', requested_by: ADMIN,
    requested_by_name: 'Quản trị trường', requested_at: T0 };

  function stubDeletion(initial: Record<string, unknown>, overrides: { post?: Response; remove?: Response } = {}) {
    let state = initial;
    return stubFetch((url, init) => {
      if (url.endsWith('/api/v1/org/exports')) return jsonResponse({ items: [] });
      if (!url.endsWith('/api/v1/org/deletion')) return undefined;
      if (init?.method === 'POST') {
        if (overrides.post) return overrides.post;
        state = SCHEDULED;
        return jsonResponse(SCHEDULED, 202);
      }
      if (init?.method === 'DELETE') {
        if (overrides.remove) return overrides.remove;
        state = NONE;
        return new Response(null, { status: 204 });
      }
      return jsonResponse(state);
    });
  }

  it('gõ đúng tên mới lên lịch được; có lịch thì hiện ngày, người lên lịch và nút hủy', async () => {
    const stub = stubDeletion(NONE);
    renderWithToaster(<DataSettings devUser={ADMIN} />);
    const card = await screen.findByRole('region', { name: 'Xóa tổ chức' });
    await within(card).findByText(/Xóa vĩnh viễn tổ chức Trường Mẫu và mọi space/);
    expect(card).toHaveTextContent('Bạn có 14 ngày để hủy');
    expect(card).toHaveTextContent('Những gì còn lại sau khi xóa');
    expect(card).toHaveTextContent('tự hết hạn sau tối đa 35 ngày');

    fireEvent.click(within(card).getByRole('button', { name: 'Xóa tổ chức…' }));
    const dialog = await screen.findByRole('dialog', { name: 'Xóa tổ chức Trường Mẫu?' });
    const confirm = within(dialog).getByRole('button', { name: 'Lên lịch xóa' });
    const input = within(dialog).getByLabelText('Gõ Trường Mẫu để xác nhận');
    expect(confirm).toBeDisabled();
    fireEvent.change(input, { target: { value: 'trường mẫu' } });
    expect(confirm).toBeDisabled();
    fireEvent.change(input, { target: { value: ' Trường Mẫu ' } });
    expect(confirm).toBeEnabled();
    fireEvent.click(confirm);

    expect(await screen.findByText(/Đã lên lịch xóa tổ chức vào/)).toBeTruthy();
    const [post] = stub.callsTo('/org/deletion').filter((call) => call.method === 'POST');
    expect(post.body).toEqual({ confirm_org_name: ' Trường Mẫu ' });
    expect(await within(card).findByText(`Tổ chức sẽ bị xóa vĩnh viễn vào ${formatDateTime(SCHEDULED.scheduled_for)}.`))
      .toBeTruthy();
    expect(card).toHaveTextContent('Lên lịch bởi Quản trị trường');
    expect(screen.queryByRole('dialog')).toBeNull();

    fireEvent.click(within(card).getByRole('button', { name: 'Hủy lịch xóa' }));
    expect(await screen.findByText('Đã hủy lịch xóa. Tổ chức được giữ nguyên.')).toBeTruthy();
    expect(stub.callsTo('/org/deletion').filter((call) => call.method === 'DELETE')).toHaveLength(1);
    expect(await within(card).findByRole('button', { name: 'Xóa tổ chức…' })).toBeTruthy();
  });

  it('máy chủ từ chối tên hoặc đã bắt đầu xóa: báo rõ tại chỗ', async () => {
    stubDeletion(NONE, { post: errorResponse(422, 'confirm_name_mismatch', 'Tên không khớp.') });
    const { unmount } = renderWithToaster(<DataSettings devUser={ADMIN} />);
    const card = await screen.findByRole('region', { name: 'Xóa tổ chức' });
    fireEvent.click(await within(card).findByRole('button', { name: 'Xóa tổ chức…' }));
    const dialog = await screen.findByRole('dialog', { name: 'Xóa tổ chức Trường Mẫu?' });
    fireEvent.change(within(dialog).getByLabelText('Gõ Trường Mẫu để xác nhận'), { target: { value: NAME } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lên lịch xóa' }));
    expect(await within(dialog).findByText(/Tên không khớp. Gõ đúng tên tổ chức/)).toBeTruthy();
    unmount();

    stubDeletion(SCHEDULED, { remove: errorResponse(409, 'deletion_in_progress', 'Đang xóa.') });
    renderWithToaster(<DataSettings devUser={ADMIN} />);
    const scheduled = await screen.findByRole('region', { name: 'Xóa tổ chức' });
    fireEvent.click(await within(scheduled).findByRole('button', { name: 'Hủy lịch xóa' }));
    expect(await within(scheduled).findByText('Đã bắt đầu xóa tổ chức; không hủy được nữa.')).toBeTruthy();
  });
});
