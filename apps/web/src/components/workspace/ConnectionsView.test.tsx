import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { renderWithToaster } from '../../test/renderWithToaster';
import { describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { ConnectionsView, useConnectionsAccess } from './ConnectionsView';
import { ApprovalModeContext, useApprovalModeState } from '../../api/useApprovalMode';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

/** Dữ liệu tổng hợp theo contract `/api/v1/connectors` (Spec 016); không phải dữ liệu thật. */
const ADMIN = 'user-b-admin';
const T0 = '2026-09-27T08:00:00Z';

const LISTING = {
  template_version: 4,
  items: [
    { connector_id: 'servicedesk', name: 'Bàn dịch vụ (fixture)', description: 'Fixture tổng hợp', origin: 'http://127.0.0.1:8765',
      risk_tier: 'R', enabled: true, tools: [
        { tool_id: 'ticket_lookup', remote_tool: 'lookup_ticket', bound_agents: ['kb-researcher'], risk_tier: 'R', bound_effects: [] },
        { tool_id: 'ticket_update_status', remote_tool: 'update_ticket_status', bound_agents: ['kb-researcher'], risk_tier: 'W',
          bound_effects: ['update_ticket_status'] }],
      reachability: 'reachable', error_code: null, latency_ms: 5, checked_at: T0, allow_write: true,
      limits: { max_output_chars: 20000, max_response_bytes: 1000000, timeout_seconds: 20, custom: ['max_output_chars'] } },
    { connector_id: 'google-workspace', name: 'Google Drive và Sheets', description: 'Chỉ đọc', origin: 'http://127.0.0.1:8766',
      risk_tier: 'RX', enabled: false, tools: [], reachability: 'unreachable', error_code: 'unavailable', latency_ms: 3, checked_at: T0 },
  ],
};

const PREVIEW = {
  connector_id: 'google-workspace', origin: 'http://127.0.0.1:8766', template_version: 4, manifest_digest: 'digest-1', enabled: false,
  tools: [
    { remote_tool: 'drive_read', tool_id: 'drive_read', description: 'Đọc file', read_only_hint: true, bindable: true, reason: null },
    { remote_tool: 'drive_search', tool_id: 'drive_search', description: 'Tìm file', read_only_hint: true, bindable: true, reason: null },
    { remote_tool: 'drive_delete', tool_id: 'drive_delete', description: 'Xóa file', read_only_hint: false, bindable: false,
      reason: 'destructive_hint' },
  ],
};

/** Danh mục connector cá nhân mặc định của test: rỗng (Spec 032; test riêng thêm mục google-personal). */
const MY_EMPTY = { template_version: 4, subject: ADMIN, items: [] };

function handler(url: string, init?: RequestInit) {
  if (url.endsWith('/api/v1/connectors/my')) return jsonResponse(MY_EMPTY);
  if (url.endsWith('/api/v1/connectors')) return jsonResponse(LISTING);
  if (url.includes('/connectors/google-workspace/tools')) return jsonResponse(PREVIEW);
  if (url.includes('/connectors/google-workspace/enable') && init?.method === 'POST') {
    return jsonResponse({ connector_id: 'google-workspace', template_version: 5, enabled: true, tool_ids: ['drive_search'],
      removed_from_agents: [] });
  }
  if (url.includes('/connectors/servicedesk/disable') && init?.method === 'POST') {
    return jsonResponse({ connector_id: 'servicedesk', template_version: 5, enabled: false, tool_ids: ['ticket_lookup'],
      removed_from_agents: ['kb-researcher'] });
  }
  return undefined;
}

/** Tab "Khám phá" liệt kê mọi connector của danh mục; trả thẻ (region) của connector. */
async function discover(name: string) {
  fireEvent.click(await screen.findByRole('tab', { name: 'Khám phá' }));
  return screen.findByRole('region', { name });
}

/** Bấm thẻ mở hộp thoại chi tiết của connector. */
async function openDetails(card: HTMLElement, name: string) {
  fireEvent.click(within(card).getByRole('button', { name: `Xem chi tiết ${name}` }));
  return screen.findByRole('dialog', { name });
}

/** Kết quả thao tác là thông báo đẩy (common/Toaster), nằm ngoài trang. */
const toasts = () => within(screen.getByRole('region', { name: 'Thông báo trạng thái' }));

describe('ConnectionsView', () => {
  it('lưới thẻ: tab Của org chỉ có connector đã kết nối, Khám phá có cả danh mục; tìm theo tên', async () => {
    stubFetch(handler);
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    // Org đã có connector bật → mở tab "Của org" trước.
    const yours = await screen.findByRole('list', { name: 'Danh mục connector' });
    expect(screen.getByRole('tab', { name: 'Của org' })).toHaveAttribute('aria-selected', 'true');
    expect(within(yours).getAllByRole('region').map((card) => card.getAttribute('aria-label'))).toEqual(['Bàn dịch vụ (fixture)']);
    const desk = within(yours).getByRole('region', { name: 'Bàn dịch vụ (fixture)' });
    // Đã bật: chỉ dấu ✓ (không lặp badge), không còn nút ＋ Kết nối.
    expect(desk).not.toHaveTextContent('Đã bật');
    expect(desk).toHaveTextContent('127.0.0.1:8765');
    expect(within(desk).queryByRole('button', { name: 'Kết nối' })).not.toBeInTheDocument();

    const google = await discover('Google Drive và Sheets');
    expect(google).toHaveTextContent('Không truy cập được');
    expect(within(google).getByRole('button', { name: 'Kết nối' })).toBeInTheDocument();
    // Máy chủ không truy cập được: chi tiết chỉ có một hành động bật, ghi rõ là thử lại (bật sẽ kiểm tra lại máy chủ).
    const googleDetails = await openDetails(google, 'Google Drive và Sheets');
    expect(within(googleDetails).getByRole('button', { name: 'Thử kết nối lại' })).toBeInTheDocument();
    expect(within(googleDetails).queryByRole('button', { name: 'Kết nối' })).not.toBeInTheDocument();
    expect(googleDetails).toHaveTextContent('Lần kiểm tra gần nhất không truy cập được máy chủ');
    fireEvent.click(within(googleDetails).getByRole('button', { name: 'Đóng' }));
    // Chỉ đếm thẻ trong lưới: trang còn phần "Tài khoản Google của bạn" và phần quản trị (Spec 032), cũng là region.
    const grid = () => screen.getByRole('list', { name: 'Danh mục connector' });
    expect(within(grid()).getAllByRole('region')).toHaveLength(2);

    fireEvent.change(screen.getByRole('searchbox', { name: 'Tìm connector' }), { target: { value: 'drive' } });
    expect(within(grid()).getAllByRole('region').map((card) => card.getAttribute('aria-label'))).toEqual(['Google Drive và Sheets']);
    fireEvent.change(screen.getByRole('searchbox', { name: 'Tìm connector' }), { target: { value: 'không có' } });
    expect(screen.getByText('Không tìm thấy connector phù hợp.')).toBeInTheDocument();
  });

  it('chi tiết: trạng thái, tool đã bật, agent đang dùng, giới hạn và mức rủi ro', async () => {
    stubFetch(handler);
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const deskCard = await screen.findByRole('region', { name: 'Bàn dịch vụ (fixture)' });
    const desk = await openDetails(deskCard, 'Bàn dịch vụ (fixture)');
    expect(desk).toHaveTextContent('Đã bật');
    expect(desk).toHaveTextContent('Truy cập được');
    expect(desk).toHaveTextContent('ticket_lookup');
    expect(desk).toHaveTextContent('kb-researcher');
    // Spec 022: mục cho ghi, tool ghi đi qua effect, giới hạn đang áp (giá trị khai riêng của connector).
    expect(desk).toHaveTextContent('Cho phép tool ghi');
    expect(desk).toHaveTextContent('mức W');
    expect(desk).toHaveTextContent('qua effect update_ticket_status (cần duyệt trước mỗi lần ghi)');
    expect(within(desk).getByTestId('connector-limits')).toHaveTextContent(
      'Giới hạn: 20000 ký tự kết quả · 1000000 byte response · timeout 20 giây (khai riêng: max_output_chars)');
    fireEvent.click(within(desk).getByRole('button', { name: /Đóng|Close/ }));

    const google = await openDetails(await discover('Google Drive và Sheets'), 'Google Drive và Sheets');
    expect(google).toHaveTextContent('Chưa bật');
    expect(google).toHaveTextContent('Mức rủi ro: RX');
  });

  it('Kết nối: xem trước tool, bỏ chọn một tool, tool không bind được bị khóa, xác nhận gửi digest + version', async () => {
    const stub = stubFetch(handler);
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const google = await discover('Google Drive và Sheets');
    fireEvent.click(within(google).getByRole('button', { name: 'Kết nối' }));
    const dialog = await screen.findByRole('dialog');
    const blocked = await within(dialog).findByRole('checkbox', { name: 'drive_delete' });
    expect(blocked).toBeDisabled();
    expect(dialog).toHaveTextContent('máy chủ khai tool có thể ghi/xóa dữ liệu');
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'drive_read' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xác nhận kết nối' }));
    expect(await toasts().findByText('Đã lưu Template version 5.')).toBeInTheDocument();
    const [call] = stub.callsTo('/connectors/google-workspace/enable');
    expect(call.body).toEqual({ expected_template_version: 4, manifest_digest: 'digest-1', tools: ['drive_search'] });
    expect(call.headers['X-Dev-User']).toBe(ADMIN);
    expect(call.headers['Idempotency-Key']).toBeTruthy();
  });

  it('Ngắt kết nối từ chi tiết: xác nhận rồi gửi expected_template_version', async () => {
    const stub = stubFetch(handler);
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const details = await openDetails(await screen.findByRole('region', { name: 'Bàn dịch vụ (fixture)' }), 'Bàn dịch vụ (fixture)');
    fireEvent.click(within(details).getByRole('button', { name: 'Ngắt kết nối' }));
    const dialog = await screen.findByRole('dialog', { name: 'Ngắt kết nối Bàn dịch vụ (fixture)?' });
    expect(dialog).toHaveTextContent('gỡ chúng khỏi mọi agent');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Ngắt kết nối' }));
    await waitFor(() => expect(stub.callsTo('/connectors/servicedesk/disable')).toHaveLength(1));
    expect(stub.callsTo('/connectors/servicedesk/disable')[0].body).toEqual({ expected_template_version: 4 });
  });

  it('lỗi server khi bật hiện trong hộp thoại', async () => {
    stubFetch((url, init) => url.includes('/enable') ? errorResponse(409, 'conflict', 'Danh sách tool của server đã đổi')
      : handler(url, init));
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const google = await discover('Google Drive và Sheets');
    fireEvent.click(within(google).getByRole('button', { name: 'Kết nối' }));
    const dialog = await screen.findByRole('dialog');
    await within(dialog).findByRole('checkbox', { name: 'drive_search' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xác nhận kết nối' }));
    expect(await within(dialog).findByText('Danh sách tool của server đã đổi')).toBeInTheDocument();
  });

  it('org chưa kết nối connector nào: mở tab Khám phá', async () => {
    stubFetch((url, init) => url.endsWith('/api/v1/connectors')
      ? jsonResponse({ ...LISTING, items: [{ ...LISTING.items[0], enabled: false, tools: [] }, LISTING.items[1]] })
      : handler(url, init));
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    expect(await screen.findByRole('tab', { name: 'Khám phá' })).toHaveAttribute('aria-selected', 'true');
    fireEvent.click(screen.getByRole('tab', { name: 'Của org' }));
    expect(screen.getByText(/Org chưa kết nối connector nào/)).toBeInTheDocument();
  });
});

/** Spec 018: connector có luồng kết nối tài khoản của org (`account`); email tổng hợp, không phải tài khoản thật. */
const EMAIL = 'tac-tu-demo@example.test';
const googleWith = (account: Record<string, unknown>, enabled = false) => ({
  ...LISTING.items[1], reachability: 'reachable', error_code: null, enabled, account,
  tools: enabled ? [{ tool_id: 'drive_search', remote_tool: 'drive_search', bound_agents: [] }] : [],
});
const listingWith = (google: Record<string, unknown>) => ({ ...LISTING, items: [LISTING.items[0], google] });

describe('ConnectionsView — tài khoản của org (Spec 018)', () => {
  it('trạng thái tài khoản: chưa kết nối / đã kết nối với email / cần kết nối lại / máy chủ không truy cập được', async () => {
    const cases: [Record<string, unknown>, boolean, string][] = [
      [{ status: 'not_connected', email: null }, false, 'Chưa kết nối tài khoản'],
      [{ status: 'connected', email: EMAIL }, false, `Đã kết nối với ${EMAIL}`],
      [{ status: 'reauth_required', email: EMAIL }, true, 'Cần kết nối lại'],
      [{ status: 'unavailable', email: null, error_code: 'unavailable' }, false, 'Máy chủ không truy cập được'],
    ];
    for (const [account, enabled, text] of cases) {
      stubFetch((url, init) => url.endsWith('/api/v1/connectors') ? jsonResponse(listingWith(googleWith(account, enabled)))
        : handler(url, init));
      const { unmount } = renderWithToaster(<ConnectionsView devUser={ADMIN} />);
      const card = await discover('Google Drive và Sheets');
      if (account.status === 'reauth_required') expect(card).toHaveTextContent('Cần kết nối lại');
      const details = await openDetails(card, 'Google Drive và Sheets');
      expect(details).toHaveTextContent(text);
      if (account.status === 'reauth_required') {
        expect(within(details).getByRole('button', { name: 'Kết nối lại' })).toBeInTheDocument();
        expect(within(details).getByRole('button', { name: 'Ngắt kết nối' })).toBeInTheDocument();
      }
      unmount();
    }
  });

  it('Kết nối khi chưa có tài khoản: cảnh báo tài khoản dùng chung rồi chuyển trình duyệt tới màn đăng nhập', async () => {
    const url = 'http://127.0.0.1:8766/oauth/fake-consent?state=s1';
    const stub = stubFetch((requested, init) => {
      if (requested.endsWith('/api/v1/connectors')) return jsonResponse(listingWith(googleWith({ status: 'not_connected', email: null })));
      if (requested.includes('/connectors/google-workspace/account-link') && init?.method === 'POST') {
        return jsonResponse({ connector_id: 'google-workspace', authorization_url: url });
      }
      return handler(requested, init);
    });
    const navigate = vi.fn();
    renderWithToaster(<ConnectionsView devUser={ADMIN} navigateExternal={navigate} />);
    const google = await discover('Google Drive và Sheets');
    fireEvent.click(within(google).getByRole('button', { name: 'Kết nối' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByRole('note')).toHaveTextContent('mọi người dùng được agent có tool này');
    expect(stub.callsTo('/tools')).toHaveLength(0); // chưa xem trước tool trước khi có tài khoản
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tiếp tục đăng nhập' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith(url));
    expect(stub.callsTo('/account-link')[0].headers['X-Dev-User']).toBe(ADMIN);
  });

  it('connector đã bật (Template bind tool) nhưng org chưa có tài khoản: nút Kết nối chỉ mở đăng nhập, không mở chọn tool', async () => {
    const url = 'http://127.0.0.1:8766/oauth/fake-consent?state=s2';
    const stub = stubFetch((requested, init) => {
      if (requested.endsWith('/api/v1/connectors')) {
        return jsonResponse(listingWith(googleWith({ status: 'not_connected', email: null }, true)));
      }
      if (requested.includes('/connectors/google-workspace/account-link') && init?.method === 'POST') {
        return jsonResponse({ connector_id: 'google-workspace', authorization_url: url });
      }
      return handler(requested, init);
    });
    const navigate = vi.fn();
    renderWithToaster(<ConnectionsView devUser={ADMIN} navigateExternal={navigate} />);
    const card = await screen.findByRole('region', { name: 'Google Drive và Sheets' });
    expect(card).toHaveTextContent('Chưa kết nối tài khoản');
    const details = await openDetails(card, 'Google Drive và Sheets');
    // Spec 092: chưa có tài khoản để ngắt, không có nút thêm tool (Template đã bind).
    expect(within(details).queryByRole('button', { name: 'Ngắt kết nối' })).not.toBeInTheDocument();
    expect(within(details).queryByRole('button', { name: 'Thêm tool vào Template này' })).not.toBeInTheDocument();
    fireEvent.click(within(details).getByRole('button', { name: 'Kết nối' }));
    const dialog = await screen.findByRole('dialog', { name: 'Kết nối tài khoản cho Google Drive và Sheets' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tiếp tục đăng nhập' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith(url));
    expect(stub.callsTo('/tools')).toHaveLength(0);
  });

  it('quay về từ màn đăng nhập: báo đã kết nối, tự mở hộp thoại chọn tool, xóa tham số khỏi URL', async () => {
    window.history.replaceState(null, '', '/settings/connectors?connector=google-workspace&oauth=connected');
    stubFetch((url, init) => url.endsWith('/api/v1/connectors')
      ? jsonResponse(listingWith(googleWith({ status: 'connected', email: EMAIL }))) : handler(url, init));
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    expect(await toasts().findByText('Đã kết nối tài khoản.')).toBeInTheDocument();
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent(`Đã kết nối với ${EMAIL}`);
    expect(await within(dialog).findByRole('checkbox', { name: 'drive_search' })).toBeChecked();
    expect(window.location.search).toBe('');
    window.history.replaceState(null, '', '/');
  });

  it('quay về khi bị từ chối: báo lỗi, không mở hộp thoại', async () => {
    window.history.replaceState(null, '', '/settings/connectors?connector=google-workspace&oauth=denied');
    stubFetch((url, init) => url.endsWith('/api/v1/connectors')
      ? jsonResponse(listingWith(googleWith({ status: 'not_connected', email: null }))) : handler(url, init));
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    expect(await toasts().findByText(/quyền truy cập bị từ chối/)).toBeInTheDocument();
    await discover('Google Drive và Sheets');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    window.history.replaceState(null, '', '/');
  });

  it('Spec 092: đã kết nối và đang dùng — luôn có Kết nối lại (chỉ đăng nhập) cạnh Ngắt kết nối', async () => {
    const url = 'http://127.0.0.1:8766/oauth/fake-consent?state=s3';
    const stub = stubFetch((requested, init) => {
      if (requested.endsWith('/api/v1/connectors')) {
        return jsonResponse(listingWith(googleWith({ status: 'connected', email: EMAIL }, true)));
      }
      if (requested.includes('/connectors/google-workspace/account-link') && init?.method === 'POST') {
        return jsonResponse({ connector_id: 'google-workspace', authorization_url: url });
      }
      return handler(requested, init);
    });
    const navigate = vi.fn();
    renderWithToaster(<ConnectionsView devUser={ADMIN} navigateExternal={navigate} />);
    const details = await openDetails(await screen.findByRole('region', { name: 'Google Drive và Sheets' }), 'Google Drive và Sheets');
    expect(within(details).getByRole('button', { name: 'Ngắt kết nối' })).toBeInTheDocument();
    expect(within(details).queryByRole('button', { name: 'Thêm tool vào Template này' })).not.toBeInTheDocument();
    expect(within(details).getByLabelText('Đang dùng ở')).toHaveTextContent('Template này: chưa gắn cho agent nào');
    fireEvent.click(within(details).getByRole('button', { name: 'Kết nối lại' }));
    const dialog = await screen.findByRole('dialog', { name: 'Kết nối tài khoản cho Google Drive và Sheets' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tiếp tục đăng nhập' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith(url));
    expect(stub.callsTo('/tools')).toHaveLength(0);
  });

  it('Spec 092: Ngắt kết nối chỉ ngắt tài khoản, liệt kê nơi đang dùng; thông báo không nói version mới', async () => {
    const google = { ...googleWith({ status: 'connected', email: EMAIL }, true),
      tools: [{ tool_id: 'drive_search', remote_tool: 'drive_search', bound_agents: ['kb-researcher'] }],
      used_elsewhere: [{ template_id: 'ops_team', name: 'Ban Quản lý đội xe', version: 5,
        agents: [{ agent_id: 'a01', name: 'Điều phối đội xe' }], spaces: ['Ban Quản lý đội xe'] }] };
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/api/v1/connectors')) return jsonResponse(listingWith(google));
      if (url.includes('/connectors/google-workspace/disable') && init?.method === 'POST') {
        return jsonResponse({ connector_id: 'google-workspace', template_version: 4, enabled: true, tool_ids: [],
          removed_from_agents: [], account_unlinked: true });
      }
      return handler(url, init);
    });
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const details = await openDetails(await screen.findByRole('region', { name: 'Google Drive và Sheets' }), 'Google Drive và Sheets');
    fireEvent.click(within(details).getByRole('button', { name: 'Ngắt kết nối' }));
    const dialog = await screen.findByRole('dialog', { name: 'Ngắt kết nối Google Drive và Sheets?' });
    expect(dialog).toHaveTextContent('Chỉ ngắt tài khoản. Agent giữ nguyên tool');
    expect(dialog).toHaveTextContent(`Tài khoản ${EMAIL} sẽ bị thu hồi quyền truy cập`);
    const usage = within(dialog).getByLabelText('Đang dùng ở');
    expect(usage).toHaveTextContent('Template này: kb-researcher');
    expect(usage).toHaveTextContent('Ban Quản lý đội xe (v5): Điều phối đội xe · space đang chạy: Ban Quản lý đội xe');
    expect(dialog).not.toHaveTextContent('Template version mới');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Ngắt kết nối' }));
    expect(await toasts().findByText('Đã ngắt tài khoản.')).toBeInTheDocument();
    expect(stub.callsTo('/connectors/google-workspace/disable')[0].body).toEqual({ expected_template_version: 4 });
  });

  it('Ngắt kết nối: server chưa thu hồi được thì cảnh báo', async () => {
    stubFetch((url, init) => {
      if (url.endsWith('/api/v1/connectors')) return jsonResponse(listingWith(googleWith({ status: 'connected', email: EMAIL }, true)));
      if (url.includes('/connectors/google-workspace/disable') && init?.method === 'POST') {
        return jsonResponse({ connector_id: 'google-workspace', template_version: 4, enabled: true, tool_ids: [],
          removed_from_agents: [], account_unlinked: false });
      }
      return handler(url, init);
    });
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const details = await openDetails(await screen.findByRole('region', { name: 'Google Drive và Sheets' }), 'Google Drive và Sheets');
    fireEvent.click(within(details).getByRole('button', { name: 'Ngắt kết nối' }));
    const dialog = await screen.findByRole('dialog', { name: 'Ngắt kết nối Google Drive và Sheets?' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Ngắt kết nối' }));
    expect(await toasts().findByText(/Chưa thu hồi được tài khoản/)).toBeInTheDocument();
  });
});

/** Spec 092: org gốc chạy Template quản trị; định nghĩa của space (GSM) dùng Google — tổng hợp, không phải dữ liệu thật. */
const USED_ELSEWHERE = [{ template_id: 'ops_team', name: 'Ban Quản lý đội xe', version: 5,
  agents: [{ agent_id: 'a01', name: 'Điều phối đội xe' }, { agent_id: 'a02', name: 'Theo dõi bảo dưỡng' }],
  spaces: ['Ban Quản lý đội xe'] }];
const usedElsewhere = (account: Record<string, unknown>) => ({ ...googleWith(account), used_elsewhere: USED_ELSEWHERE });

describe('ConnectionsView — connector dùng ở Template của space (Spec 092)', () => {
  it('thẻ ở tab Của org, chi tiết liệt kê định nghĩa + space; chưa kết nối thì Kết nối chỉ mở đăng nhập', async () => {
    const url = 'http://127.0.0.1:8766/oauth/fake-consent?state=s4';
    const stub = stubFetch((requested, init) => {
      if (requested.endsWith('/api/v1/connectors')) {
        return jsonResponse({ ...LISTING, items: [{ ...LISTING.items[0], enabled: false, tools: [] },
          usedElsewhere({ status: 'not_connected', email: null })] });
      }
      if (requested.includes('/connectors/google-workspace/account-link') && init?.method === 'POST') {
        return jsonResponse({ connector_id: 'google-workspace', authorization_url: url });
      }
      return handler(requested, init);
    });
    const navigate = vi.fn();
    renderWithToaster(<ConnectionsView devUser={ADMIN} navigateExternal={navigate} />);
    const yours = await screen.findByRole('list', { name: 'Danh mục connector' });
    expect(screen.getByRole('tab', { name: 'Của org' })).toHaveAttribute('aria-selected', 'true');
    const card = within(yours).getByRole('region', { name: 'Google Drive và Sheets' });
    expect(card).toHaveTextContent('Chưa kết nối tài khoản');
    expect(within(card).queryByRole('button', { name: 'Kết nối' })).not.toBeInTheDocument(); // không còn ＋ thêm tool
    const details = await openDetails(card, 'Google Drive và Sheets');
    expect(details).toHaveTextContent('Template khác đang dùng');
    expect(details).not.toHaveTextContent('Chưa bật');
    expect(within(details).getByLabelText('Đang dùng ở')).toHaveTextContent(
      'Ban Quản lý đội xe (v5): Điều phối đội xe, Theo dõi bảo dưỡng · space đang chạy: Ban Quản lý đội xe');
    expect(within(details).getByLabelText('Đang dùng ở')).not.toHaveTextContent('Template này');
    expect(within(details).queryByRole('button', { name: 'Ngắt kết nối' })).not.toBeInTheDocument();
    fireEvent.click(within(details).getByRole('button', { name: 'Kết nối' }));
    const dialog = await screen.findByRole('dialog', { name: 'Kết nối tài khoản cho Google Drive và Sheets' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tiếp tục đăng nhập' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith(url));
    expect(stub.callsTo('/tools')).toHaveLength(0);
  });

  it('quay về từ màn đăng nhập: báo đã kết nối, không tự mở hộp thoại chọn tool', async () => {
    window.history.replaceState(null, '', '/settings/connectors?connector=google-workspace&oauth=connected');
    const stub = stubFetch((url, init) => url.endsWith('/api/v1/connectors')
      ? jsonResponse(listingWith(usedElsewhere({ status: 'connected', email: EMAIL }))) : handler(url, init));
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    expect(await toasts().findByText('Đã kết nối tài khoản.')).toBeInTheDocument();
    await screen.findByRole('region', { name: 'Google Drive và Sheets' });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(stub.callsTo('/tools')).toHaveLength(0);
    window.history.replaceState(null, '', '/');
  });

  it('đã kết nối: Kết nối lại, Ngắt kết nối và nút riêng Thêm tool vào Template này (mở chọn tool)', async () => {
    stubFetch((url, init) => url.endsWith('/api/v1/connectors')
      ? jsonResponse(listingWith(usedElsewhere({ status: 'connected', email: EMAIL }))) : handler(url, init));
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const details = await openDetails(await screen.findByRole('region', { name: 'Google Drive và Sheets' }), 'Google Drive và Sheets');
    expect(within(details).getByRole('button', { name: 'Kết nối lại' })).toBeInTheDocument();
    expect(within(details).getByRole('button', { name: 'Ngắt kết nối' })).toBeInTheDocument();
    fireEvent.click(within(details).getByRole('button', { name: 'Thêm tool vào Template này' }));
    const dialog = await screen.findByRole('dialog', { name: 'Kết nối Google Drive và Sheets' });
    expect(await within(dialog).findByRole('checkbox', { name: 'drive_search' })).toBeChecked();
  });

  it('connector không có tài khoản: xác nhận ngắt liệt kê agent bị gỡ tool', async () => {
    stubFetch(handler);
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const details = await openDetails(await screen.findByRole('region', { name: 'Bàn dịch vụ (fixture)' }), 'Bàn dịch vụ (fixture)');
    fireEvent.click(within(details).getByRole('button', { name: 'Ngắt kết nối' }));
    const dialog = await screen.findByRole('dialog', { name: 'Ngắt kết nối Bàn dịch vụ (fixture)?' });
    expect(dialog).toHaveTextContent('Agent bị gỡ tool: kb-researcher');
    expect(dialog).not.toHaveTextContent('Chỉ ngắt tài khoản');
  });
});

function AccessProbe({ devUser }: { devUser: string }) {
  return <p>{useConnectionsAccess(devUser) ? 'có quyền' : 'không quyền'}</p>;
}

describe('quyền mục Kết nối', () => {
  it('useConnectionsAccess: 200 → hiện, 403 → ẩn', async () => {
    stubFetch(handler);
    const { unmount } = render(<AccessProbe devUser={ADMIN} />);
    expect(await screen.findByText('có quyền')).toBeInTheDocument();
    unmount();
    stubFetch((url) => url.includes('/connectors') ? errorResponse(403, 'forbidden', 'viewer_denied') : undefined);
    render(<AccessProbe devUser="user-b-desk-head" />);
    await waitFor(() => expect(screen.getByText('không quyền')).toBeInTheDocument());
  });
});

describe('ConnectionsView — tool ghi của Google (Spec 023)', () => {
  it('tài khoản chưa cấp quyền ghi: cảnh báo + nút kết nối lại mở luồng đăng nhập; tool ghi không chọn được', async () => {
    const google = { ...googleWith({ status: 'connected', email: EMAIL, write_access: false }, true), allow_write: true };
    const preview = { ...PREVIEW, tools: [
      PREVIEW.tools[1],
      { remote_tool: 'sheets_append_rows', tool_id: 'sheets_append_rows', description: 'Thêm dòng', read_only_hint: false,
        bindable: false, reason: 'write_tool' },
    ] };
    stubFetch((url, init) => {
      if (url.endsWith('/api/v1/connectors')) return jsonResponse(listingWith(google));
      if (url.includes('/connectors/google-workspace/tools')) return jsonResponse(preview);
      return handler(url, init);
    });
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const details = await openDetails(await screen.findByRole('region', { name: 'Google Drive và Sheets' }), 'Google Drive và Sheets');
    expect(within(details).getByRole('note')).toHaveTextContent('Tài khoản chưa cấp quyền ghi');
    fireEvent.click(within(details).getByRole('button', { name: 'Kết nối lại để cấp quyền ghi' }));
    expect(await screen.findByRole('dialog')).toHaveTextContent('mỗi lần ghi chỉ chạy sau khi được duyệt');
  });

  it('đã cấp quyền ghi thì không cảnh báo; tool ghi trong hộp thoại xem trước bị khóa với lý do', async () => {
    const google = { ...googleWith({ status: 'connected', email: EMAIL, write_access: true }), allow_write: true };
    const preview = { ...PREVIEW, tools: [
      PREVIEW.tools[1],
      { remote_tool: 'sheets_append_rows', tool_id: 'sheets_append_rows', description: 'Thêm dòng', read_only_hint: false,
        bindable: false, reason: 'write_tool' },
    ] };
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/api/v1/connectors')) return jsonResponse(listingWith(google));
      if (url.includes('/connectors/google-workspace/tools')) return jsonResponse(preview);
      return handler(url, init);
    });
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const card = await discover('Google Drive và Sheets');
    expect(card).not.toHaveTextContent('Tài khoản chưa cấp quyền ghi');
    fireEvent.click(within(card).getByRole('button', { name: 'Kết nối' }));
    const dialog = await screen.findByRole('dialog');
    expect(await within(dialog).findByRole('checkbox', { name: 'sheets_append_rows' })).toBeDisabled();
    expect(dialog).toHaveTextContent('tool ghi: deployment không cho ghi qua connector này');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xác nhận kết nối' }));
    await waitFor(() => expect(stub.callsTo('/connectors/google-workspace/enable')).toHaveLength(1));
    expect(stub.callsTo('/connectors/google-workspace/enable')[0].body).toMatchObject({ tools: ['drive_search'] });
  });

  it('Spec 091: tool ghi nằm trong nhóm Cho phép thay đổi, không chọn sẵn, hiện ai duyệt; chọn cả nhóm thì bật', async () => {
    const google = { ...googleWith({ status: 'connected', email: EMAIL, write_access: true }), allow_write: true };
    const preview = { ...PREVIEW, tools: [
      PREVIEW.tools[1],
      { remote_tool: 'sheets_append_rows', tool_id: 'sheets_append_rows', description: 'Thêm dòng', read_only_hint: false,
        bindable: true, reason: null, risk_tier: 'W', approval: 'auto' },
      { remote_tool: 'calendar_create_event', tool_id: 'calendar_create_event', description: 'Tạo sự kiện', read_only_hint: false,
        bindable: true, reason: null, risk_tier: 'W', approval: 'human' },
    ] };
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/api/v1/connectors')) return jsonResponse(listingWith(google));
      if (url.includes('/connectors/google-workspace/tools')) return jsonResponse(preview);
      return handler(url, init);
    });
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    fireEvent.click(within(await discover('Google Drive và Sheets')).getByRole('button', { name: 'Kết nối' }));
    const dialog = await screen.findByRole('dialog');
    const writes = await within(dialog).findByRole('group', { name: 'Cho phép thay đổi' });
    expect(within(dialog).getByRole('checkbox', { name: 'drive_search' })).toBeChecked();
    expect(within(writes).getByRole('checkbox', { name: 'sheets_append_rows' })).not.toBeChecked();
    expect(within(writes).getByRole('checkbox', { name: 'calendar_create_event' })).not.toBeChecked();
    expect(writes).toHaveTextContent('bộ duyệt tự động');
    expect(writes).toHaveTextContent('luôn chờ người duyệt');
    fireEvent.click(within(writes).getByRole('checkbox', { name: 'Cho phép thay đổi dữ liệu qua connector này' }));
    expect(within(writes).getByRole('checkbox', { name: 'sheets_append_rows' })).toBeChecked();
    expect(within(writes).getByRole('checkbox', { name: 'calendar_create_event' })).toBeChecked();
    fireEvent.click(within(writes).getByRole('checkbox', { name: 'calendar_create_event' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xác nhận kết nối' }));
    await waitFor(() => expect(stub.callsTo('/connectors/google-workspace/enable')).toHaveLength(1));
    expect(stub.callsTo('/connectors/google-workspace/enable')[0].body).toMatchObject({
      tools: ['drive_search', 'sheets_append_rows'] });
  });

  it('Spec 176: không còn phần Kho tài liệu, trang Kết nối không gọi /corpora', async () => {
    const stub = stubFetch(handler);
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    await screen.findByRole('tab', { name: 'Khám phá' });
    await waitFor(() => expect(stub.callsTo('/api/v1/connectors')).not.toHaveLength(0));
    expect(screen.queryByTestId(/^corpus-/)).not.toBeInTheDocument();
    expect(stub.callsTo('/api/v1/corpora')).toHaveLength(0);
  });
});

describe('ConnectionsView — thêm tool cho connector đã bật (Spec 163 §3)', () => {
  it('đã bật và đã kết nối: Thêm tool mở xem trước, tool đã bật được đánh dấu và khóa, chỉ gửi tool mới', async () => {
    const preview = { ...PREVIEW, enabled: true, tools: [
      { ...PREVIEW.tools[0], bindable: false, reason: 'already_enabled' },
      { ...PREVIEW.tools[1] },
    ] };
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/api/v1/connectors')) return jsonResponse(listingWith(googleWith({ status: 'connected', email: EMAIL }, true)));
      if (url.includes('/connectors/google-workspace/tools')) return jsonResponse(preview);
      return handler(url, init);
    });
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const details = await openDetails(await screen.findByRole('region', { name: 'Google Drive và Sheets' }), 'Google Drive và Sheets');
    fireEvent.click(within(details).getByRole('button', { name: 'Thêm tool' }));
    const dialog = await screen.findByRole('dialog', { name: 'Thêm tool cho Google Drive và Sheets' });
    const enabled = await within(dialog).findByRole('checkbox', { name: 'drive_read' });
    expect(enabled).toBeChecked();
    expect(enabled).toBeDisabled();
    expect(dialog).toHaveTextContent('đã bật');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Thêm tool đã chọn' }));
    expect(await toasts().findByText('Đã lưu Template version 5.')).toBeInTheDocument();
    expect(stub.callsTo('/connectors/google-workspace/enable')[0].body).toMatchObject({ tools: ['drive_search'] });
  });

  it('agent khai không giới hạn thư mục: chi tiết nói rõ thay vì "đọc: không"', async () => {
    const google = { ...googleWith({ status: 'connected', email: EMAIL }, true), scope_kind: 'folders', scope_required: false,
      agent_scopes: [{ agent_id: 'admin-assistant', read: [], write: [], unrestricted: true }] };
    stubFetch((url, init) => url.endsWith('/api/v1/connectors') ? jsonResponse(listingWith(google)) : handler(url, init));
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const details = await openDetails(await discover('Google Drive và Sheets'), 'Google Drive và Sheets');
    expect(details).toHaveTextContent('admin-assistant — không giới hạn thư mục (khai trong Template)');
  });
});

describe('ConnectionsView — phạm vi theo agent (Spec 039)', () => {
  it('chi tiết liệt kê phạm vi đọc/ghi của từng agent; tool khai một lần dùng chung', async () => {
    const google = { ...googleWith({ status: 'connected', email: EMAIL }, true),
      tools: [{ tool_id: 'drive_read', remote_tool: 'drive_read', bound_agents: ['gsm-ha-tang-sac', 'gsm-noti-bot'],
        risk_tier: 'RX', bound_effects: [], binding_scope: [] }],
      scope_kind: 'folders', scope_required: false, agent_scopes: [
        { agent_id: 'gsm-ha-tang-sac', read: ['env:DRIVE_TRAM_SAC'], write: ['env:DRIVE_BAO_CAO'] },
        { agent_id: 'gsm-noti-bot', read: ['env:DRIVE_CANH_BAO'], write: [] }] };
    stubFetch((url, init) => url.endsWith('/api/v1/connectors') ? jsonResponse(listingWith(google)) : handler(url, init));
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const details = await openDetails(await discover('Google Drive và Sheets'), 'Google Drive và Sheets');
    expect(details).toHaveTextContent('Agent đang dùng: gsm-ha-tang-sac, gsm-noti-bot');
    expect(details).toHaveTextContent('Phạm vi theo agent (folders)');
    expect(details).toHaveTextContent('gsm-ha-tang-sac — đọc: env:DRIVE_TRAM_SAC; ghi: env:DRIVE_BAO_CAO');
    expect(details).toHaveTextContent('gsm-noti-bot — đọc: env:DRIVE_CANH_BAO; ghi: không');
  });
});

/** Spec 032: phần "Tài khoản Google của bạn" — member thường thấy, tự link/ngắt tài khoản cá nhân của mình. */
const MY_EMAIL = 'minh@example.test';
const myWith = (account: Record<string, unknown>, enabled = true) => ({
  template_version: 4, subject: ADMIN, items: [
    { connector_id: 'google-personal', name: 'Google Workspace cá nhân', description: 'Tài khoản của riêng bạn',
      risk_tier: 'RX', allow_write: true, enabled, tool_ids: enabled ? ['personal_calendar_list_events'] : [],
      account: { kind: 'user', ...account } },
  ],
});

describe('ConnectionsView — tài khoản cá nhân (Spec 032)', () => {
  it('hiện trạng thái tài khoản cá nhân và tool đã bật; chưa kết nối thì hiện nút Kết nối', async () => {
    stubFetch((url, init) => url.endsWith('/api/v1/connectors/my') ? jsonResponse(myWith({
      status: 'connected', email: MY_EMAIL, error_code: null, write_access: true })) : handler(url, init));
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const card = await screen.findByRole('region', { name: 'Google Workspace cá nhân' });
    expect(card).toHaveTextContent(`Đã kết nối với ${MY_EMAIL}`);
    expect(card).toHaveTextContent('personal_calendar_list_events');
    expect(within(card).getByRole('button', { name: 'Ngắt kết nối' })).toBeInTheDocument();
  });

  it('Kết nối tài khoản cá nhân: gọi route /my (không cần connector.manage) rồi chuyển trình duyệt', async () => {
    const url = 'http://127.0.0.1:8766/oauth/fake-consent?state=s2';
    const stub = stubFetch((requested, init) => {
      if (requested.endsWith('/api/v1/connectors/my')) return jsonResponse(myWith({ status: 'not_connected', email: null }));
      if (requested.includes('/connectors/my/google-personal/account-link') && init?.method === 'POST') {
        return jsonResponse({ connector_id: 'google-personal', authorization_url: url });
      }
      return handler(requested, init);
    });
    const navigate = vi.fn();
    renderWithToaster(<ConnectionsView devUser={ADMIN} navigateExternal={navigate} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Kết nối' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('tài khoản cá nhân của riêng bạn');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tiếp tục đăng nhập' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith(url));
    expect(stub.callsTo('/connectors/my/google-personal/account-link')[0].headers['X-Dev-User']).toBe(ADMIN);
  });

  it('Ngắt tài khoản cá nhân: xác nhận rồi DELETE, báo kết quả thu hồi', async () => {
    const stub = stubFetch((requested, init) => {
      if (requested.endsWith('/api/v1/connectors/my')) return jsonResponse(myWith({
        status: 'connected', email: MY_EMAIL, error_code: null, write_access: true }));
      if (requested.includes('/connectors/my/google-personal/account') && init?.method === 'DELETE') {
        return jsonResponse({ connector_id: 'google-personal', revoked: true,
          account: { kind: 'user', status: 'not_connected', email: null, error_code: null, write_access: false } });
      }
      return handler(requested, init);
    });
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Ngắt kết nối' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent(`Tài khoản ${MY_EMAIL} sẽ bị thu hồi quyền truy cập`);
    fireEvent.click(within(dialog).getByRole('button', { name: 'Ngắt kết nối' }));
    expect(await toasts().findByText('Đã ngắt tài khoản cá nhân.')).toBeInTheDocument();
    expect(stub.callsTo('/connectors/my/google-personal/account')[0].headers['X-Dev-User']).toBe(ADMIN);
  });

  // Spec 057 (sửa 06/10/2026): kết nối tài khoản cá nhân chỉ nhận đúng tài khoản Google đã liên kết.
  it('hộp thoại Kết nối nói rõ tài khoản phải chọn; quay về với account_mismatch thì báo chọn sai tài khoản', async () => {
    window.history.replaceState(null, '', '/settings/connectors?connector=google-personal&oauth=error&reason=account_mismatch');
    stubFetch((requested, init) => requested.endsWith('/api/v1/connectors/my')
      ? jsonResponse({ ...myWith({ status: 'not_connected', email: null }), expected_email: MY_EMAIL })
      : handler(requested, init));
    renderWithToaster(<ConnectionsView devUser={ADMIN} navigateExternal={vi.fn()} />);
    // Dòng chữ tải danh mục cũng là role="status": tìm đúng thông báo trong các status.
    const mismatch = `Bạn đã chọn tài khoản Google khác với tài khoản đăng nhập (${MY_EMAIL}). Hãy chọn đúng tài khoản.`;
    expect(await toasts().findByText(mismatch)).toBeInTheDocument();
    expect(window.location.search).toBe('');
    fireEvent.click(await screen.findByRole('button', { name: 'Kết nối' }));
    expect(await screen.findByRole('dialog')).toHaveTextContent(`chọn tài khoản ${MY_EMAIL}`);
    window.history.replaceState(null, '', '/');
  });
});

/** Spec 057 Q14: công tắc rảnh/bận trong "Tài khoản Google của bạn", lưu vào preference dùng chung với chế độ duyệt. */
function WithPreferences({ children }: { children: ReactNode }) {
  const state = useApprovalModeState(ADMIN);
  return <ApprovalModeContext.Provider value={state}>{children}</ApprovalModeContext.Provider>;
}

describe('ConnectionsView — cho đồng nghiệp xem lúc rảnh/bận (Spec 057 Q14)', () => {
  it('mặc định bật; tắt thì PUT /me/preferences với calendar_freebusy_shared=false (server giữ approval_mode)', async () => {
    const prefs = { approval_mode: 'plan_first', effective_approval_mode: 'plan_first', org_auto_mode_disabled: false,
      version: 2, calendar_freebusy_shared: true };
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/api/v1/me/preferences')) {
        return init?.method === 'PUT'
          ? jsonResponse({ ...prefs, ...JSON.parse(String(init.body)), version: 3 }) : jsonResponse(prefs);
      }
      return handler(url, init);
    });
    renderWithToaster(<WithPreferences><ConnectionsView devUser={ADMIN} /></WithPreferences>);
    const toggle = await screen.findByRole('switch', { name: 'Cho đồng nghiệp xem lúc rảnh/bận' });
    await waitFor(() => expect(toggle).toBeChecked());
    expect(screen.getByText('Chỉ chia sẻ khung giờ bận để đặt lịch họp, không chia sẻ tên hay nội dung cuộc họp.'))
      .toBeInTheDocument();

    fireEvent.click(toggle);
    await waitFor(() => expect(stub.calls.some((call) => call.method === 'PUT')).toBe(true));
    expect(stub.calls.find((call) => call.method === 'PUT')?.body).toEqual({
      calendar_freebusy_shared: false, expected_version: 2 });
    await waitFor(() => expect(toggle).not.toBeChecked());
  });

  it('server chưa trả field (backend cũ): hiện bật theo mặc định', async () => {
    stubFetch((url, init) => url.endsWith('/api/v1/me/preferences')
      ? jsonResponse({ approval_mode: 'auto', effective_approval_mode: 'auto', version: 0 }) : handler(url, init));
    renderWithToaster(<WithPreferences><ConnectionsView devUser={ADMIN} /></WithPreferences>);
    expect(await screen.findByRole('switch', { name: 'Cho đồng nghiệp xem lúc rảnh/bận' })).toBeChecked();
  });
});

/** Spec 130 §9.2: server theo chuẩn connector (nhiều tài khoản); dữ liệu tổng hợp. */
const SHOP = { account_id: 'a1a1a1a1a1a1a1a1', label: 'Shop Hoa Mai', default: true, status: 'connected', health: 'ok',
  problems: [], action: null, write_access: true, missing_scopes: [], connected_at: T0, legacy: false };
const ADS = { account_id: 'b2b2b2b2b2b2b2b2', label: 'Ads Hoa Mai', default: false, status: 'reauth_required',
  health: 'reauth_required', problems: ['reauth_required'], action: 'reconnect', write_access: null, missing_scopes: [],
  connected_at: T0, legacy: false };
const metaWith = (accounts: Record<string, unknown>[], health: string | null = 'reauth_required') => ({
  template_version: 4,
  items: [{ connector_id: 'meta', name: 'Meta (Facebook, Instagram)', description: 'Trang và quảng cáo',
    origin: 'http://127.0.0.1:8770', risk_tier: 'RX', enabled: true, allow_write: true,
    tools: [{ tool_id: 'meta_list_pages', remote_tool: 'meta_list_pages', bound_agents: ['content-lead'], risk_tier: 'R', bound_effects: [] }],
    reachability: 'reachable', error_code: null, latency_ms: 4, checked_at: T0,
    account: { kind: 'org', status: 'connected', email: null, error_code: null, write_access: true, accounts, health } }],
});

describe('ConnectionsView — nhiều tài khoản (Spec 130)', () => {
  it('thẻ báo tài khoản cần đăng nhập lại và số tài khoản; chi tiết liệt kê từng tài khoản với trạng thái bằng chữ', async () => {
    stubFetch((url, init) => url.endsWith('/api/v1/connectors') ? jsonResponse(metaWith([SHOP, ADS])) : handler(url, init));
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const card = await screen.findByRole('region', { name: 'Meta (Facebook, Instagram)' });
    expect(card).toHaveTextContent('Cần đăng nhập lại');
    expect(card).toHaveTextContent('2 tài khoản');
    const details = await openDetails(card, 'Meta (Facebook, Instagram)');
    const list = within(details).getByRole('list', { name: 'Tài khoản đã kết nối của Meta (Facebook, Instagram)' });
    const shop = within(list).getByRole('listitem', { name: 'Shop Hoa Mai' });
    const ads = within(list).getByRole('listitem', { name: 'Ads Hoa Mai' });
    expect(shop).toHaveTextContent('Mặc định');
    expect(shop).toHaveTextContent('Đã kết nối');
    expect(ads).toHaveTextContent('Cần đăng nhập lại');
    expect(ads).toHaveTextContent('Nhà cung cấp không còn chấp nhận phiên đăng nhập này');
    // Tài khoản mặc định không có nút Đặt làm mặc định; tài khoản cần đăng nhập lại có nút Kết nối lại nổi bật.
    expect(within(shop).queryByRole('button', { name: /làm tài khoản mặc định/ })).not.toBeInTheDocument();
    expect(within(ads).getByRole('button', { name: 'Kết nối lại Ads Hoa Mai' })).toHaveClass('primary');
    // Server nhiều tài khoản: không còn nút Kết nối lại chung ở chân hộp thoại; nút ngắt ở chân là ngắt mọi tài khoản.
    expect(within(details).queryByRole('button', { name: 'Kết nối lại' })).not.toBeInTheDocument();
    fireEvent.click(within(details).getByRole('button', { name: 'Ngắt mọi tài khoản' }));
    expect(await screen.findByRole('dialog', { name: 'Ngắt kết nối Meta (Facebook, Instagram)?' }))
      .toHaveTextContent('Cả 2 tài khoản sẽ bị thu hồi quyền truy cập');
  });

  it('Kết nối lại đúng một tài khoản và Thêm tài khoản: gửi account_id hoặc body rỗng rồi chuyển trình duyệt', async () => {
    const url = 'http://127.0.0.1:8770/oauth/fake-consent?state=s3';
    const stub = stubFetch((requested, init) => {
      if (requested.endsWith('/api/v1/connectors')) return jsonResponse(metaWith([SHOP, ADS]));
      if (requested.includes('/connectors/meta/account-link') && init?.method === 'POST') {
        return jsonResponse({ connector_id: 'meta', authorization_url: url });
      }
      return handler(requested, init);
    });
    const navigate = vi.fn();
    renderWithToaster(<ConnectionsView devUser={ADMIN} navigateExternal={navigate} />);
    const card = await screen.findByRole('region', { name: 'Meta (Facebook, Instagram)' });
    let details = await openDetails(card, 'Meta (Facebook, Instagram)');
    fireEvent.click(within(details).getByRole('button', { name: 'Kết nối lại Ads Hoa Mai' }));
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Tiếp tục đăng nhập' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith(url));
    expect(stub.callsTo('/connectors/meta/account-link')[0].body).toEqual({ account_id: ADS.account_id });

    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Hủy' }));
    details = await openDetails(card, 'Meta (Facebook, Instagram)');
    fireEvent.click(within(details).getByRole('button', { name: 'Thêm tài khoản' }));
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Tiếp tục đăng nhập' }));
    await waitFor(() => expect(stub.callsTo('/connectors/meta/account-link')).toHaveLength(2));
    expect(stub.callsTo('/connectors/meta/account-link')[1].body).toBeNull();
  });

  it('tài sản của tài khoản (Page, Instagram, ad account): mở thì tải, loại và trạng thái bằng chữ (Spec 132)', async () => {
    const withAssets = { ...SHOP, assets_count: 3 };
    const stub = stubFetch((requested, init) => {
      if (requested.endsWith('/api/v1/connectors')) return jsonResponse(metaWith([withAssets, ADS]));
      if (requested.includes('/connectors/meta/assets')) {
        return jsonResponse({ connector_id: 'meta', account_id: SHOP.account_id, assets: [
          { id: '1110000000000001', name: 'Hoa Mai Shop', kind: 'facebook_page' },
          { id: '17841400000000001', name: 'hoamai.shop', kind: 'instagram_account' },
          { id: 'act_1001', name: 'Hoa Mai Ads', kind: 'ad_account', currency: 'VND', status: 'disabled' },
        ] });
      }
      return handler(requested, init);
    });
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const card = await screen.findByRole('region', { name: 'Meta (Facebook, Instagram)' });
    const details = await openDetails(card, 'Meta (Facebook, Instagram)');
    const shop = within(details).getByRole('listitem', { name: 'Shop Hoa Mai' });
    // Tài khoản không có tài sản (ADS) thì không có nút xem tài sản; chưa mở thì chưa gọi API.
    expect(within(details).getAllByRole('button', { name: /tài sản/ })).toHaveLength(1);
    expect(stub.callsTo('/connectors/meta/assets')).toHaveLength(0);
    const toggle = within(shop).getByRole('button', { name: 'Xem 3 tài sản' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(toggle);
    const assets = await within(shop).findByRole('list', { name: 'Tài sản của Shop Hoa Mai' });
    expect(stub.callsTo('/connectors/meta/assets')[0].url).toContain(`account_id=${SHOP.account_id}`);
    const items = within(assets).getAllByRole('listitem');
    expect(items[0]).toHaveTextContent('Hoa Mai Shop');
    expect(items[0]).toHaveTextContent('Page Facebook');
    expect(items[1]).toHaveTextContent('Instagram');
    expect(items[2]).toHaveTextContent('Tài khoản quảng cáo');
    expect(items[2]).toHaveTextContent('VND');
    expect(items[2]).toHaveTextContent('Bị vô hiệu hóa');
    expect(within(shop).getByRole('button', { name: 'Ẩn tài sản' })).toHaveAttribute('aria-expanded', 'true');
    // Đóng rồi mở lại: không tải lại.
    fireEvent.click(within(shop).getByRole('button', { name: 'Ẩn tài sản' }));
    fireEvent.click(within(shop).getByRole('button', { name: 'Xem 3 tài sản' }));
    expect(await within(shop).findByRole('list', { name: 'Tài sản của Shop Hoa Mai' })).toBeInTheDocument();
    expect(stub.callsTo('/connectors/meta/assets')).toHaveLength(1);
  });

  it('trần chi tiêu trên dòng tài khoản quảng cáo: đặt, đổi, bỏ; Page không có trần (Spec 135)', async () => {
    const withAssets = { ...SHOP, assets_count: 2 };
    let cap: number | null = null;
    const stub = stubFetch((requested, init) => {
      if (requested.endsWith('/api/v1/connectors')) return jsonResponse(metaWith([withAssets, ADS]));
      if (requested.includes('/connectors/meta/assets')) {
        return jsonResponse({ connector_id: 'meta', account_id: SHOP.account_id, assets: [
          { id: '1110000000000001', name: 'Hoa Mai Shop', kind: 'facebook_page' },
          { id: 'act_1001', name: 'Hoa Mai Ads', kind: 'ad_account', currency: 'VND', status: 'active', monthly_cap: cap },
        ] });
      }
      if (requested.includes('/connectors/meta/spend-caps/act_1001') && init?.method === 'PUT') {
        cap = (JSON.parse(String(init.body)) as { monthly_cap: number | null }).monthly_cap;
        return jsonResponse({ connector_id: 'meta', ad_account_id: 'act_1001', monthly_cap: cap, currency: cap ? 'VND' : null });
      }
      return handler(requested, init);
    });
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const card = await screen.findByRole('region', { name: 'Meta (Facebook, Instagram)' });
    const details = await openDetails(card, 'Meta (Facebook, Instagram)');
    const shop = within(details).getByRole('listitem', { name: 'Shop Hoa Mai' });
    fireEvent.click(within(shop).getByRole('button', { name: 'Xem 2 tài sản' }));
    const assets = await within(shop).findByRole('list', { name: 'Tài sản của Shop Hoa Mai' });
    const [page, ads] = within(assets).getAllByRole('listitem');
    expect(within(page).queryByTestId('spend-cap')).not.toBeInTheDocument();
    expect(within(ads).getByTestId('spend-cap')).toHaveTextContent('Chưa đặt trần chi tiêu');
    fireEvent.click(within(ads).getByRole('button', { name: 'Đặt trần chi tiêu cho Hoa Mai Ads' }));
    const field = within(ads).getByLabelText('Trần chi tiêu một tháng (VND)');
    const save = within(ads).getByRole('button', { name: 'Lưu trần' });
    fireEvent.change(field, { target: { value: 'năm triệu' } });
    expect(save).toBeDisabled();
    fireEvent.change(field, { target: { value: '5.000.000' } });
    expect(ads).toHaveTextContent(/= 5\.000\.000\s?₫ một tháng/);
    fireEvent.click(save);
    await waitFor(() => expect(toasts().getByText(/Đã lưu trần chi tiêu: 5\.000\.000\s?₫ một tháng/)).toBeInTheDocument());
    expect(stub.callsTo('/connectors/meta/spend-caps/act_1001')[0].body).toEqual({ monthly_cap: 5_000_000 });
    expect(within(ads).getByTestId('spend-cap')).toHaveTextContent(/Trần chi tiêu: 5\.000\.000\s?₫ một tháng/);
    fireEvent.click(within(ads).getByRole('button', { name: 'Đổi trần chi tiêu của Hoa Mai Ads' }));
    expect(within(ads).getByLabelText('Trần chi tiêu một tháng (VND)')).toHaveValue('5.000.000');
    fireEvent.click(within(ads).getByRole('button', { name: 'Bỏ trần' }));
    await waitFor(() => expect(toasts().getByText('Đã bỏ trần chi tiêu')).toBeInTheDocument());
    expect(stub.callsTo('/connectors/meta/spend-caps/act_1001')[1].body).toEqual({ monthly_cap: null });
    expect(within(ads).getByTestId('spend-cap')).toHaveTextContent('Chưa đặt trần chi tiêu');
  });

  it('Đặt làm mặc định: POST rồi báo và tải lại danh sách', async () => {
    const ok = { ...ADS, status: 'connected', health: 'ok', problems: [], action: null };
    const stub = stubFetch((requested, init) => {
      if (requested.endsWith('/api/v1/connectors')) return jsonResponse(metaWith([SHOP, ok], 'ok'));
      if (requested.includes(`/connectors/meta/accounts/${ADS.account_id}/default`) && init?.method === 'POST') {
        return jsonResponse({ connector_id: 'meta', accounts: [{ ...SHOP, default: false }, { ...ok, default: true }], health: 'ok' });
      }
      return handler(requested, init);
    });
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const card = await screen.findByRole('region', { name: 'Meta (Facebook, Instagram)' });
    expect(card).not.toHaveTextContent('Cần đăng nhập lại');
    const details = await openDetails(card, 'Meta (Facebook, Instagram)');
    expect(details).toHaveTextContent('Agent dùng tài khoản mặc định khi yêu cầu không nói rõ tài khoản nào.');
    fireEvent.click(within(details).getByRole('button', { name: 'Đặt Ads Hoa Mai làm tài khoản mặc định' }));
    await waitFor(() => expect(toasts().getByText('Đã đặt Ads Hoa Mai làm tài khoản mặc định.')).toBeInTheDocument());
    expect(stub.callsTo('/api/v1/connectors').filter((call) => call.url.endsWith('/api/v1/connectors')).length)
      .toBeGreaterThan(1);
  });

  it('Ngắt một tài khoản: xác nhận trong dòng nói rõ cái gì được giữ và tài khoản mặc định mới, rồi DELETE', async () => {
    const stub = stubFetch((requested, init) => {
      if (requested.endsWith('/api/v1/connectors')) return jsonResponse(metaWith([SHOP, ADS]));
      if (requested.includes(`/connectors/meta/accounts/${SHOP.account_id}`) && init?.method === 'DELETE') {
        return jsonResponse({ connector_id: 'meta', accounts: [{ ...ADS, default: true }], health: 'reauth_required', revoked: true });
      }
      return handler(requested, init);
    });
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const card = await screen.findByRole('region', { name: 'Meta (Facebook, Instagram)' });
    const details = await openDetails(card, 'Meta (Facebook, Instagram)');
    fireEvent.click(within(details).getByRole('button', { name: 'Ngắt tài khoản Shop Hoa Mai' }));
    const confirm = within(details).getByRole('group', { name: 'Ngắt tài khoản Shop Hoa Mai?' });
    expect(confirm).toHaveTextContent('Những gì agent đã lấy về trước đó (tin nhắn, file, kết quả trong cuộc trò chuyện) vẫn giữ nguyên');
    expect(confirm).toHaveTextContent('Ads Hoa Mai sẽ thành tài khoản mặc định.');
    expect(stub.calls.filter((call) => call.method === 'DELETE')).toHaveLength(0);
    fireEvent.click(within(confirm).getByRole('button', { name: 'Ngắt tài khoản' }));
    await waitFor(() => expect(toasts().getByText('Đã ngắt tài khoản Shop Hoa Mai.')).toBeInTheDocument());
    expect(stub.calls.filter((call) => call.method === 'DELETE').map((call) => call.url))
      .toEqual([expect.stringContaining(`/connectors/meta/accounts/${SHOP.account_id}`)]);
  });

  it('kết nối lại bằng danh tính khác (account_mismatch ở connector org): báo cAI không đổi gì, gợi ý Thêm tài khoản', async () => {
    window.history.replaceState(null, '', '/settings/connectors?connector=meta&oauth=error&reason=account_mismatch&account=x');
    stubFetch((url, init) => url.endsWith('/api/v1/connectors') ? jsonResponse(metaWith([SHOP, ADS])) : handler(url, init));
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    expect(await toasts().findByText(/Bạn đã đăng nhập bằng tài khoản khác với tài khoản cần kết nối lại/)).toBeInTheDocument();
    expect(window.location.search).toBe('');
  });

  it('tài khoản cá nhân trên server nhiều tài khoản: danh sách thay cho dòng trạng thái; admin chưa bật thì nói rõ', async () => {
    const expiring = { ...SHOP, label: MY_EMAIL, health: 'expiring', problems: ['expiring'], expires_at: '2026-10-30T08:00:00Z' };
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/api/v1/connectors/my')) {
        return jsonResponse(myWith({ status: 'connected', email: MY_EMAIL, write_access: true, accounts: [expiring],
          health: 'expiring' }, false));
      }
      if (url.includes(`/connectors/my/google-personal/accounts/${SHOP.account_id}`) && init?.method === 'DELETE') {
        return jsonResponse({ connector_id: 'google-personal', accounts: [], health: null, revoked: true });
      }
      return handler(url, init);
    });
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const card = await screen.findByRole('region', { name: 'Google Workspace cá nhân' });
    expect(card).toHaveTextContent('Admin chưa bật cho tổ chức');
    const mine = within(card).getByRole('listitem', { name: MY_EMAIL });
    expect(mine).toHaveTextContent('Sắp hết hạn');
    expect(mine).toHaveTextContent('Phiên đăng nhập hết hạn lúc');
    expect(within(card).queryByRole('button', { name: 'Ngắt kết nối' })).not.toBeInTheDocument();
    fireEvent.click(within(mine).getByRole('button', { name: `Ngắt tài khoản ${MY_EMAIL}` }));
    expect(within(mine).getByRole('group')).toHaveTextContent('Đây là tài khoản cuối cùng');
    fireEvent.click(within(mine).getByRole('button', { name: 'Ngắt tài khoản' }));
    await waitFor(() => expect(stub.calls.some((call) => call.method === 'DELETE')).toBe(true));
  });
});

/** Spec 131 §5: trang chọn file Google Drive (Google Picker) cho tài khoản dùng `drive.file`; dữ liệu tổng hợp. */
const PICKER_ACCOUNT = { ...SHOP, label: MY_EMAIL, assets_count: 0 };
const myPicker = (account: Record<string, unknown>, enabled = true) => {
  const view = myWith({ status: 'connected', email: MY_EMAIL, write_access: true, accounts: [account], health: 'ok' }, enabled);
  return { ...view, items: view.items.map((item) => ({ ...item, picker: true })) };
};

describe('ConnectionsView — chọn file cho cAI (Spec 131 §5)', () => {
  it('Chọn file cho cAI: xin link trang chọn file, mở cửa sổ con, nhận kết quả thì báo và tải lại tài khoản', async () => {
    const pickerUrl = 'http://127.0.0.1:8766/oauth/google/picker?state=p1';
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/api/v1/connectors/my')) return jsonResponse(myPicker(PICKER_ACCOUNT));
      if (url.includes(`/connectors/my/google-personal/accounts/${SHOP.account_id}/picker-link`) && init?.method === 'POST') {
        return jsonResponse({ connector_id: 'google-personal', account_id: SHOP.account_id, picker_url: pickerUrl, expires_in: 600 });
      }
      return handler(url, init);
    });
    const popup = { closed: false } as Window;
    const open = vi.spyOn(window, 'open').mockReturnValue(popup);
    try {
      renderWithToaster(<ConnectionsView devUser={ADMIN} />);
      const card = await screen.findByRole('region', { name: 'Google Workspace cá nhân' });
      const mine = within(card).getByRole('listitem', { name: MY_EMAIL });
      expect(mine).toHaveTextContent('Chưa chọn file nào cho cAI.');
      const choose = within(mine).getByRole('button', { name: `Chọn file Google Drive cho cAI bằng ${MY_EMAIL}` });
      expect(choose).toHaveClass('primary');
      fireEvent.click(choose);
      expect(await within(mine).findByText('Đang chờ bạn chọn file ở cửa sổ mới…')).toBeInTheDocument();
      expect(open).toHaveBeenCalledWith(pickerUrl, 'cai-connect', 'popup,width=1080,height=760');
      expect(stub.callsTo('/picker-link')[0].headers['X-Dev-User']).toBe(ADMIN);
      // Tin từ origin khác hoặc của connector khác bị bỏ qua.
      window.dispatchEvent(new MessageEvent('message', { origin: 'http://evil.example', data: {
        type: 'cai:oauth-return', connector: 'google-personal', result: 'picked', reason: null, count: 9 } }));
      window.dispatchEvent(new MessageEvent('message', { origin: window.location.origin, data: {
        type: 'cai:oauth-return', connector: 'google-personal', result: 'picked', reason: null, count: 2, skipped: 0,
        account: SHOP.account_id } }));
      expect(await toasts().findByText('Đã thêm 2 mục cho cAI.')).toBeInTheDocument();
      expect(screen.queryByText('Đang chờ bạn chọn file ở cửa sổ mới…')).not.toBeInTheDocument();
      await waitFor(() => expect(stub.callsTo('/api/v1/connectors/my').length).toBeGreaterThanOrEqual(2));
    } finally {
      open.mockRestore();
    }
  });

  it('cửa sổ con đã đóng trước khi kết quả tới: thôi chờ, tải lại danh sách, kết quả tới sau vẫn được báo', async () => {
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/api/v1/connectors/my')) return jsonResponse(myPicker(PICKER_ACCOUNT));
      if (url.includes('/picker-link') && init?.method === 'POST') {
        return jsonResponse({ connector_id: 'google-personal', account_id: SHOP.account_id,
          picker_url: 'http://127.0.0.1:8766/oauth/google/picker?state=p2', expires_in: 600 });
      }
      return handler(url, init);
    });
    const popup = { closed: false } as { closed: boolean };
    const open = vi.spyOn(window, 'open').mockReturnValue(popup as Window);
    try {
      renderWithToaster(<ConnectionsView devUser={ADMIN} />);
      const card = await screen.findByRole('region', { name: 'Google Workspace cá nhân' });
      const mine = within(card).getByRole('listitem', { name: MY_EMAIL });
      fireEvent.click(within(mine).getByRole('button', { name: `Chọn file Google Drive cho cAI bằng ${MY_EMAIL}` }));
      expect(await within(mine).findByText('Đang chờ bạn chọn file ở cửa sổ mới…')).toBeInTheDocument();
      const loads = stub.callsTo('/api/v1/connectors/my').length;
      popup.closed = true;
      await waitFor(() => expect(screen.queryByText('Đang chờ bạn chọn file ở cửa sổ mới…')).not.toBeInTheDocument(),
        { timeout: 2000 });
      await waitFor(() => expect(stub.callsTo('/api/v1/connectors/my').length).toBeGreaterThan(loads));
      window.dispatchEvent(new MessageEvent('message', { origin: window.location.origin, data: {
        type: 'cai:oauth-return', connector: 'google-personal', result: 'picked', reason: null, count: 2, skipped: 0,
        account: SHOP.account_id } }));
      expect(await toasts().findByText('Đã thêm 2 mục cho cAI.')).toBeInTheDocument();
    } finally {
      open.mockRestore();
    }
  });

  it('file đã chọn là tài sản của tài khoản cá nhân: loại, trạng thái thư mục và link Drive', async () => {
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/api/v1/connectors/my')) return jsonResponse(myPicker({ ...PICKER_ACCOUNT, assets_count: 2 }));
      if (url.includes('/connectors/my/google-personal/assets')) {
        return jsonResponse({ connector_id: 'google-personal', account_id: SHOP.account_id, assets: [
          { id: 'fake-doc-1', name: 'Quy trình (tổng hợp)', kind: 'drive_file', url: 'https://drive.example.invalid/file/fake-doc-1' },
          { id: 'fake-folder-1', name: 'GSM (tổng hợp)', kind: 'drive_folder', status: 'listed' },
          { id: 'fake-bad', name: 'Link lạ', kind: 'drive_file', url: 'javascript:alert(1)' },
        ] });
      }
      return handler(url, init);
    });
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const card = await screen.findByRole('region', { name: 'Google Workspace cá nhân' });
    const mine = within(card).getByRole('listitem', { name: MY_EMAIL });
    expect(within(mine).getByRole('button', { name: `Chọn file Google Drive cho cAI bằng ${MY_EMAIL}` })).not.toHaveClass('primary');
    fireEvent.click(within(mine).getByRole('button', { name: 'Xem 2 mục đã chọn' }));
    const assets = await within(mine).findByRole('list', { name: `Tài sản của ${MY_EMAIL}` });
    expect(stub.callsTo('/connectors/my/google-personal/assets')[0].url).toContain(`account_id=${SHOP.account_id}`);
    expect(within(assets).getByRole('link', { name: 'Quy trình (tổng hợp)' }))
      .toHaveAttribute('href', 'https://drive.example.invalid/file/fake-doc-1');
    expect(within(assets).queryByRole('link', { name: 'Link lạ' })).not.toBeInTheDocument();
    expect(assets).toHaveTextContent('File Drive');
    expect(assets).toHaveTextContent('Thư mục Drive');
    expect(assets).toHaveTextContent('cAI đọc cả thư mục');
    expect(mine).toHaveTextContent('Muốn thêm, bấm Chọn file cho cAI.');
  });

  it('quay về cùng tab sau trang chọn file: báo không thêm được mục nào, xóa tham số, không mở hộp thoại chọn tool', async () => {
    window.history.replaceState(null, '', `/settings/connectors?connector=google-personal&picker=picked&count=0&skipped=1&account=${SHOP.account_id}`);
    stubFetch((url, init) => url.endsWith('/api/v1/connectors/my') ? jsonResponse(myPicker(PICKER_ACCOUNT)) : handler(url, init));
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    expect(await toasts().findByText(/Chưa thêm mục nào: tài khoản này không đọc được các mục đã chọn/)).toBeInTheDocument();
    expect(window.location.search).toBe('');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    window.history.replaceState(null, '', '/');
  });

  it('admin chưa bật connector cá nhân: nói rõ vì sao, không mời Kết nối; tài khoản đã có vẫn ngắt được', async () => {
    stubFetch((url, init) => url.endsWith('/api/v1/connectors/my')
      ? jsonResponse(myWith({ status: 'not_connected', email: null }, false)) : handler(url, init));
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const card = await screen.findByRole('region', { name: 'Google Workspace cá nhân' });
    expect(within(card).getByRole('note')).toHaveTextContent('Quản trị viên chưa bật connector này cho tổ chức');
    expect(within(card).queryByRole('button', { name: 'Kết nối' })).not.toBeInTheDocument();
  });
});

/** Spec 175 §5: Google có cả hai loại tài khoản — admin của org gốc chọn agent dùng tài khoản nào. */
const ORG_EMAIL = 'drive@company.example.test';
const twoModes = (overrides: Record<string, unknown> = {}) => ({
  ...LISTING,
  items: [LISTING.items[0], {
    ...LISTING.items[1], name: 'Google Workspace', reachability: 'reachable', error_code: null,
    account_modes: ['personal', 'shared'], account_mode: 'personal', account_mode_version: 0, account_mode_editable: true,
    account: { kind: 'user', linked_accounts: 3, status: 'connected', email: ORG_EMAIL, error_code: null, write_access: true,
      accounts: [{ account_id: 'acct-org-1', label: ORG_EMAIL, default: true, status: 'connected', health: 'ok', problems: [],
        action: null, write_access: true, missing_scopes: [] }], health: 'ok' },
    ...overrides }],
});

describe('ConnectionsView — chế độ tài khoản (Spec 175)', () => {
  it('Của từng người: đếm người đã kết nối, tài khoản tổ chức không dùng; đổi sang Dùng chung qua hộp xác nhận', async () => {
    let body: Record<string, unknown> | null = null;
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/api/v1/connectors')) return jsonResponse(twoModes());
      if (url.includes('/connectors/google-workspace/account-mode') && init?.method === 'PUT') {
        body = JSON.parse(String(init.body));
        return jsonResponse({ connector_id: 'google-workspace', account_mode: 'shared', account_mode_version: 1,
          previous_mode: 'personal' });
      }
      return handler(url, init);
    });
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const card = await screen.findByRole('region', { name: 'Google Workspace' });
    expect(card).toHaveTextContent('Của từng người');
    const details = await openDetails(card, 'Google Workspace');
    const choice = within(details).getByRole('group', { name: 'Agent dùng tài khoản nào' });
    expect(within(choice).getByRole('radio', { name: /Của từng người/ })).toBeChecked();
    expect(choice).toHaveTextContent(`thấy và làm được những gì tài khoản ${ORG_EMAIL} làm được`);
    expect(details).toHaveTextContent('3 người đã kết nối');
    const unused = within(details).getByTestId('unused-org-account');
    expect(unused).toHaveTextContent('Tài khoản của tổ chức (không dùng ở chế độ Của từng người)');
    expect(unused).toHaveTextContent(ORG_EMAIL);
    fireEvent.click(within(choice).getByRole('radio', { name: /Dùng chung của tổ chức/ }));
    const confirm = await screen.findByRole('dialog', { name: 'Đổi sang "Dùng chung của tổ chức"?' });
    expect(confirm).toHaveTextContent('kể cả file người hỏi không được xem');
    expect(confirm).toHaveTextContent('Đề xuất đang chờ duyệt vẫn chạy theo chế độ lúc đề xuất');
    fireEvent.click(within(confirm).getByRole('button', { name: 'Đổi chế độ' }));
    expect(await toasts().findByText('Đã đổi sang "Dùng chung của tổ chức".')).toBeInTheDocument();
    expect(body).toEqual({ mode: 'shared', expected_version: 0 });
    expect(stub.callsTo('/connectors/google-workspace/account-mode')[0].headers['Idempotency-Key']).toBeTruthy();
  });

  it('ngắt tài khoản tổ chức không dùng ở chế độ Của từng người: DELETE từng tài khoản của org', async () => {
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/api/v1/connectors')) return jsonResponse(twoModes());
      if (url.includes('/connectors/google-workspace/accounts/acct-org-1') && init?.method === 'DELETE') {
        return jsonResponse({ connector_id: 'google-workspace', account_id: 'acct-org-1', had_account: true, revoked: true });
      }
      return handler(url, init);
    });
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const details = await openDetails(await screen.findByRole('region', { name: 'Google Workspace' }), 'Google Workspace');
    fireEvent.click(within(within(details).getByTestId('unused-org-account')).getByRole('button', { name: 'Ngắt kết nối' }));
    await waitFor(() => expect(stub.callsTo('/connectors/google-workspace/accounts/acct-org-1')).toHaveLength(1));
  });

  it('space: chế độ của org gốc chỉ xem, không đổi được', async () => {
    stubFetch((url, init) => url.endsWith('/api/v1/connectors')
      ? jsonResponse(twoModes({ account_mode: 'shared', account_mode_editable: false,
        account: { kind: 'org', linked_accounts: 0, status: 'connected', email: ORG_EMAIL, error_code: null, write_access: true,
          accounts: [], health: 'ok' } }))
      : handler(url, init));
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const details = await openDetails(await screen.findByRole('region', { name: 'Google Workspace' }), 'Google Workspace');
    const choice = within(details).getByRole('group', { name: 'Agent dùng tài khoản nào' });
    expect(within(choice).getByRole('radio', { name: /Dùng chung của tổ chức/ })).toBeChecked();
    for (const radio of within(choice).getAllByRole('radio')) expect(radio).toBeDisabled();
    expect(choice).toHaveTextContent('Chế độ do tổ chức gốc chọn.');
  });

  it('Tài khoản của bạn ở chế độ Dùng chung: nói tài khoản riêng không được dùng, chỉ còn Ngắt kết nối', async () => {
    stubFetch((url, init) => url.endsWith('/api/v1/connectors/my') ? jsonResponse({ template_version: 4, subject: ADMIN, items: [
      { connector_id: 'google-workspace', name: 'Google Workspace', description: 'Drive, Sheets, Calendar', risk_tier: 'RX',
        allow_write: true, enabled: true, tool_ids: ['drive_search'], account_mode: 'shared',
        account: { kind: 'user', status: 'connected', email: MY_EMAIL, error_code: null, write_access: true } }] })
      : handler(url, init));
    renderWithToaster(<ConnectionsView devUser={ADMIN} />);
    const card = await screen.findByRole('region', { name: 'Google Workspace' });
    expect(within(card).getByRole('note')).toHaveTextContent('Tổ chức đang dùng tài khoản chung; tài khoản của bạn không được dùng.');
    expect(within(card).getByRole('button', { name: 'Ngắt kết nối' })).toBeInTheDocument();
    expect(within(card).queryByRole('button', { name: 'Kết nối' })).not.toBeInTheDocument();
    expect(card).not.toHaveTextContent('drive_search');
  });
});
