import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderWithToaster } from '../../test/renderWithToaster';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { OrgSettings } from './OrgSettings';

/** Dữ liệu tổng hợp theo contract `/api/v1/settings/organization` (Spec 177 §3). */
const ADMIN = 'user-new-admin';
const DEFAULTS = { timezone: 'Asia/Ho_Chi_Minh', workday_start: '09:30', workday_end: '17:30', workdays: [1, 2, 3, 4, 5],
  approval_ttl_hours: 24 };
const FRESH = { ...DEFAULTS, defaults: DEFAULTS, using_defaults: Object.keys(DEFAULTS), version: 0 };
const CUSTOM = { ...FRESH, timezone: 'Asia/Tokyo', approval_ttl_hours: 2, using_defaults: ['workday_start', 'workday_end',
  'workdays'], version: 3 };

afterEach(() => vi.unstubAllGlobals());

function section(name: string) {
  return screen.getByRole('region', { name });
}

describe('OrgSettings (Spec 177 §3)', () => {
  it('hiện mặc định và chỉ gửi trường đã đổi, kèm version', async () => {
    const stub = stubFetch((url, init) => {
      if (!url.includes('/api/v1/settings/organization')) return undefined;
      if (init?.method === 'PUT') return jsonResponse({ ...CUSTOM, version: 1 });
      return jsonResponse(FRESH);
    });
    renderWithToaster(<OrgSettings devUser={ADMIN} />);
    const zone = await screen.findByLabelText('Múi giờ của tổ chức') as HTMLSelectElement;
    expect(zone.value).toBe('Asia/Ho_Chi_Minh');
    expect(within(section('Múi giờ')).getByText('Mặc định: Asia/Ho Chi Minh')).toBeTruthy();
    expect(within(section('Giờ làm việc')).getByText('Mặc định: Thứ Hai, Thứ Ba, Thứ Tư, Thứ Năm, Thứ Sáu')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Về mặc định' })).toBeNull();
    const save = screen.getByRole('button', { name: 'Lưu' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);

    fireEvent.change(zone, { target: { value: 'Asia/Tokyo' } });
    fireEvent.click(within(section('Giờ làm việc')).getByLabelText('Thứ Bảy'));
    fireEvent.change(screen.getByLabelText('Số giờ chờ duyệt'), { target: { value: '2' } });
    fireEvent.click(save);

    expect(await screen.findByText('Đã lưu thiết lập của tổ chức.')).toBeTruthy();
    const [put] = stub.callsTo('/settings/organization').filter((call) => call.method === 'PUT');
    expect(put.body).toEqual({ expected_version: 0, timezone: 'Asia/Tokyo', workdays: [1, 2, 3, 4, 5, 6],
      approval_ttl_hours: 2 });
    expect(put.headers['Idempotency-Key']).toBeTruthy();
  });

  it('về mặc định gửi null cho đúng trường đó', async () => {
    const stub = stubFetch((url, init) => {
      if (!url.includes('/api/v1/settings/organization')) return undefined;
      if (init?.method === 'PUT') return jsonResponse({ ...CUSTOM, timezone: 'Asia/Ho_Chi_Minh', version: 4 });
      return jsonResponse(CUSTOM);
    });
    renderWithToaster(<OrgSettings devUser={ADMIN} />);
    const zoneSection = await screen.findByRole('region', { name: 'Múi giờ' });
    expect((within(zoneSection).getByLabelText('Múi giờ của tổ chức') as HTMLSelectElement).value).toBe('Asia/Tokyo');
    fireEvent.click(within(zoneSection).getByRole('button', { name: 'Về mặc định' }));
    expect((within(zoneSection).getByLabelText('Múi giờ của tổ chức') as HTMLSelectElement).value).toBe('Asia/Ho_Chi_Minh');
    fireEvent.click(screen.getByRole('button', { name: 'Lưu' }));
    await waitFor(() => expect(stub.callsTo('/settings/organization').some((call) => call.method === 'PUT')).toBe(true));
    const [put] = stub.callsTo('/settings/organization').filter((call) => call.method === 'PUT');
    expect(put.body).toEqual({ expected_version: 3, timezone: null });
  });

  it('chặn giờ kết thúc trước giờ bắt đầu và ngày làm việc trống trước khi gửi', async () => {
    const stub = stubFetch((url) => (url.includes('/api/v1/settings/organization') ? jsonResponse(FRESH) : undefined));
    renderWithToaster(<OrgSettings devUser={ADMIN} />);
    const hours = await screen.findByRole('region', { name: 'Giờ làm việc' });
    fireEvent.change(within(hours).getByLabelText('Kết thúc'), { target: { value: '08:00' } });
    expect(within(hours).getByRole('alert').textContent).toBe('Giờ kết thúc phải sau giờ bắt đầu.');
    expect((screen.getByRole('button', { name: 'Lưu' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(within(hours).getByLabelText('Kết thúc'), { target: { value: '17:30' } });
    for (const day of ['Thứ Hai', 'Thứ Ba', 'Thứ Tư', 'Thứ Năm', 'Thứ Sáu']) fireEvent.click(within(hours).getByLabelText(day));
    expect(within(hours).getByRole('alert').textContent).toBe('Chọn ít nhất một ngày.');
    fireEvent.change(screen.getByLabelText('Số giờ chờ duyệt'), { target: { value: '200' } });
    expect(screen.getByText('Nhập số giờ nguyên từ 1 đến 168.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Lưu' }));
    expect(stub.callsTo('/settings/organization').some((call) => call.method === 'PUT')).toBe(false);
  });

  it('bị sửa ở nơi khác (409) thì báo và tải lại bản mới nhất', async () => {
    let reads = 0;
    stubFetch((url, init) => {
      if (!url.includes('/api/v1/settings/organization')) return undefined;
      if (init?.method === 'PUT') return errorResponse(409, 'conflict', 'Thiết lập đã được sửa ở nơi khác.');
      reads += 1;
      return jsonResponse(reads === 1 ? FRESH : CUSTOM);
    });
    renderWithToaster(<OrgSettings devUser={ADMIN} />);
    fireEvent.change(await screen.findByLabelText('Số giờ chờ duyệt'), { target: { value: '12' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu' }));
    expect(await screen.findByText(/Thiết lập vừa được sửa ở nơi khác/)).toBeTruthy();
    await waitFor(() => expect((screen.getByLabelText('Số giờ chờ duyệt') as HTMLInputElement).value).toBe('2'));
    expect((screen.getByLabelText('Múi giờ của tổ chức') as HTMLSelectElement).value).toBe('Asia/Tokyo');
  });

  it('lỗi giá trị của server hiện ở đúng trường', async () => {
    stubFetch((url, init) => {
      if (!url.includes('/api/v1/settings/organization')) return undefined;
      if (init?.method === 'PUT') {
        return errorResponse(422, 'invalid_org_setting', 'timezone: phải là múi giờ IANA (vd Asia/Ho_Chi_Minh)');
      }
      return jsonResponse(FRESH);
    });
    renderWithToaster(<OrgSettings devUser={ADMIN} />);
    fireEvent.change(await screen.findByLabelText('Múi giờ của tổ chức'), { target: { value: 'Asia/Tokyo' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu' }));
    expect((await within(section('Múi giờ')).findByRole('alert')).textContent)
      .toBe('phải là múi giờ IANA (vd Asia/Ho_Chi_Minh)');
  });
});
