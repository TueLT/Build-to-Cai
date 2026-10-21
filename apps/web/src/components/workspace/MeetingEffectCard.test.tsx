import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MANAGER, MEMBERS, REVIEWER, WithDirectory, directoryValue } from '../../test/fixtures';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { ApprovalPanel } from './ApprovalPanel';
import { calendarAction, calendarErrorCode, formatMeetingWhen, meetingMinutes, parseAttendees } from './MeetingEffectCard';

/** Dữ liệu tổng hợp (Spec 057 §5): email `*.example.test`, không phải người thật. */
const MANAGER_EMAIL = 'manager@org-sample.example.test';
const REVIEWER_EMAIL = 'reviewer@org-sample.example.test';
const DIRECTORY = directoryValue({
  members: new Map(MEMBERS.map((item) => [item.member_id, item.member_id === MANAGER
    ? { ...item, google_email: MANAGER_EMAIL, google_linked: true }
    : item.member_id === REVIEWER ? { ...item, google_email: REVIEWER_EMAIL, google_linked: true } : item])),
});

const calendarTool = (name: string) => ({
  connector: 'mcp', connector_id: 'google-personal', input_schema: {}, remote_tool: name, risk_tier: 'W',
  server_origin: 'http://127.0.0.1:8766', tool_id: name, preview: null,
});

const createView = (fields: Record<string, unknown>, tool = 'personal_calendar_create_event') => ({
  proposal_id: 'prop-1', run_id: 'run-1', revision: 1, version: 1, status: 'pending', kind: 'effect',
  action: 'calendar_create_event', approver_ref: MANAGER, recipient_ref: 'gsm-quan-ly-doi-xe', candidates: [], content_digest: 'd',
  expires_at: '2099-01-01T00:00:00Z', source_refs: [], effect_ref: null, step: null,
  canonical_payload: { title: 'Đặt họp rà soát', summary: 'Đề xuất họp.', fields },
  tool_effect: calendarTool(tool),
});

const CREATE_FIELDS = {
  summary: 'Rà soát lịch bảo dưỡng', start: '2026-10-07T09:30:00+07:00', end: '2026-10-07T10:30:00+07:00',
  attendees: JSON.stringify([REVIEWER_EMAIL, 'outsider@elsewhere.example.test']), timezone: 'Asia/Ho_Chi_Minh',
  calendar_id: '', description: '', location: '', add_meet_link: true,
};

function open(view: object, decision?: () => Response) {
  const stub = stubFetch((url, init) => {
    if (url.endsWith('/approvals/prop-1/decisions') && init?.method === 'POST') return decision?.();
    if (url.endsWith('/approvals/prop-1')) return jsonResponse(view);
    return undefined;
  });
  render(
    <WithDirectory value={DIRECTORY}>
      <ApprovalPanel proposalId="prop-1" devUser={MANAGER} onClose={vi.fn()} />
    </WithDirectory>,
  );
  return stub;
}

afterEach(() => vi.unstubAllGlobals());

describe('MeetingEffectCard — thẻ duyệt sự kiện lịch họp (Spec 057 §5)', () => {
  it('nhận diện tool Calendar cá nhân theo tool_id hoặc remote_tool', () => {
    expect(calendarAction(calendarTool('personal_calendar_create_event') as never)).toBe('create');
    expect(calendarAction({ ...calendarTool('x'), tool_id: 'google-personal.personal_calendar_update_event' } as never)).toBe('update');
    expect(calendarAction({ ...calendarTool('personal_calendar_delete_event'), tool_id: 'calendar_delete_event' } as never)).toBe('delete');
    expect(calendarAction(calendarTool('calendar_create_event') as never)).toBeNull();
    expect(calendarAction(null)).toBeNull();
  });

  it('định dạng giờ VN, thời lượng, attendees JSON', () => {
    expect(formatMeetingWhen('2026-10-07T02:30:00Z', '2026-10-07T03:45:00Z', 'vi', { allDay: 'cả ngày' }))
      .toMatch(/07\/10\/2026 · 09:30–10:45$/);
    expect(formatMeetingWhen('2026-10-07', '2026-10-08', 'vi', { allDay: 'cả ngày' })).toMatch(/07\/10\/2026 · cả ngày$/);
    expect(meetingMinutes('2026-10-07T09:30:00+07:00', '2026-10-07T10:45:00+07:00')).toBe(75);
    expect(parseAttendees('["a@x.example.test", "b@x.example.test"]')).toEqual(['a@x.example.test', 'b@x.example.test']);
    expect(parseAttendees('')).toEqual([]);
    expect(calendarErrorCode('tool failed: not_organizer')).toBe('not_organizer');
    // Spec 131: mã chung của connector kit, khớp nguyên mã (không nhầm mã khác có cùng đuôi).
    expect(calendarErrorCode(null, "MCP server báo lỗi khi chạy 'personal_calendar_create_event' (mã account_reauth_required)"))
      .toBe('account_reauth_required');
    expect(calendarErrorCode('account_not_connected')).toBe('account_not_connected');
    expect(calendarErrorCode('user_account_not_connected')).toBe('user_account_not_connected');
    expect(calendarErrorCode('connector_account_not_connected')).toBeNull();
  });

  it('tạo họp: tiêu đề, giờ VN, thời lượng, người mời theo tên, có link Meet', async () => {
    open(createView(CREATE_FIELDS));
    const card = await screen.findByTestId('meeting-card');
    expect(card).toHaveTextContent('Tạo cuộc họp');
    expect(within(card).getByTestId('meeting-title')).toHaveTextContent('Rà soát lịch bảo dưỡng');
    expect(within(card).getByTestId('meeting-when')).toHaveTextContent(/07\/10\/2026 · 09:30–10:30 · 1 giờ$/);
    const invitees = within(card).getByRole('list', { name: 'Người được mời' });
    expect(within(invitees).getByText('Chuyên viên rà soát 1')).toHaveAttribute('title', REVIEWER_EMAIL);
    expect(within(invitees).getByText('outsider@elsewhere.example.test (không có trong danh bạ)')).toBeInTheDocument();
    expect(within(card).getByTestId('meeting-meet')).toHaveTextContent('Có link Google Meet');
    expect(card).toHaveTextContent('Google gửi lời mời qua email');
    // Không còn bảng đối số thô của tool.
    expect(screen.queryByText('Sẽ gọi tool')).not.toBeInTheDocument();
  });

  it('dời họp: chỉ hiện những gì thay đổi; hủy họp: nói rõ sự kiện bị xóa', async () => {
    open(createView({ event_id: 'evt-42', calendar_id: '', summary: '', start: '2026-10-08T14:00:00+07:00',
      end: '2026-10-08T14:30:00+07:00', description: '', location: '', attendees: '', timezone: '' },
    'personal_calendar_update_event'));
    const card = await screen.findByTestId('meeting-card');
    expect(card).toHaveTextContent('Dời / sửa cuộc họp');
    expect(card).toHaveTextContent('Chỉ các mục dưới đây thay đổi');
    expect(card).toHaveTextContent('Giờ mới');
    expect(within(card).getByTestId('meeting-when')).toHaveTextContent(/08\/10\/2026 · 14:00–14:30 · 30 phút$/);
    expect(card).not.toHaveTextContent('Tiêu đề mới');
    expect(within(card).queryByTestId('meeting-meet')).toBeNull();
    expect(card).toHaveTextContent('evt-42');
  });

  it('hủy họp', async () => {
    open(createView({ event_id: 'evt-42', calendar_id: '' }, 'personal_calendar_delete_event'));
    const card = await screen.findByTestId('meeting-card');
    expect(card).toHaveTextContent('Hủy cuộc họp');
    expect(card).toHaveTextContent('Sự kiện này sẽ bị xóa khỏi Google Calendar của bạn.');
  });

  it('lỗi user_account_not_connected khi duyệt: thông báo dễ hiểu + link Cài đặt › Kết nối', async () => {
    open(createView(CREATE_FIELDS),
      () => errorResponse(409, 'user_account_not_connected', 'subject has no account'));
    fireEvent.click(await screen.findByDisplayValue('approve'));
    fireEvent.click(screen.getByRole('button', { name: 'Duyệt và cho chạy' }));
    const notice = await screen.findByTestId('calendar-error');
    expect(notice).toHaveTextContent('Bạn cần kết nối Google Calendar của mình ở Cài đặt › Kết nối.');
    expect(within(notice).getByRole('link', { name: 'Mở Cài đặt › Kết nối' })).toHaveAttribute('href', '/settings/connectors');
  });

  it('lỗi account_reauth_required của connector kit: nhắc kết nối lại + link Cài đặt › Kết nối', async () => {
    open(createView(CREATE_FIELDS),
      () => errorResponse(409, 'account_reauth_required', 'token revoked'));
    fireEvent.click(await screen.findByDisplayValue('approve'));
    fireEvent.click(screen.getByRole('button', { name: 'Duyệt và cho chạy' }));
    const notice = await screen.findByTestId('calendar-error');
    expect(notice).toHaveTextContent('Kết nối Google Calendar của bạn đã hết hạn: kết nối lại ở Cài đặt › Kết nối.');
    expect(within(notice).getByRole('link', { name: 'Mở Cài đặt › Kết nối' })).toHaveAttribute('href', '/settings/connectors');
  });

  it('lỗi attendee_not_in_org (422) có thông báo riêng', async () => {
    open(createView(CREATE_FIELDS), () => errorResponse(422, 'attendee_not_in_org', 'outsider'));
    fireEvent.click(await screen.findByDisplayValue('approve'));
    fireEvent.click(screen.getByRole('button', { name: 'Duyệt và cho chạy' }));
    expect(await screen.findByTestId('calendar-error')).toHaveTextContent('Chỉ mời được thành viên đã liên kết email Google.');
  });

  it('màn duyệt đầy đủ cũng hiện thẻ cuộc họp (kèm đối số kỹ thuật)', async () => {
    stubFetch((url) => (url.endsWith('/approvals/prop-1') ? jsonResponse(createView(CREATE_FIELDS)) : undefined));
    render(
      <WithDirectory value={DIRECTORY}>
        <ApprovalPanel proposalId="prop-1" devUser={MANAGER} onClose={vi.fn()} />
      </WithDirectory>,
    );
    const card = await screen.findByTestId('meeting-card');
    expect(card).toHaveTextContent('Rà soát lịch bảo dưỡng');
    expect(screen.getByRole('table', { name: 'Đối số sẽ gửi' })).toBeInTheDocument();
  });
});
