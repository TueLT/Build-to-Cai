/**
 * Thẻ duyệt sự kiện lịch họp (Spec 057 §5): khi effect gọi tool Calendar cá nhân (`personal_calendar_create_event`,
 * `…_update_event`, `…_delete_event`) thì phiếu duyệt hiện cuộc họp ở dạng người đọc được thay cho bảng đối số — tiêu
 * đề, ngày giờ theo giờ Việt Nam (`Asia/Ho_Chi_Minh`), thời lượng, người được mời theo tên trong danh bạ (đối chiếu
 * `google_email` của member), có tạo link Google Meet không, và với dời/hủy: những gì thay đổi.
 *
 * Chỉ trình bày lại đúng đối số đã bind digest (`payload.fields`), không dựng thêm nội dung. Lỗi riêng của luồng họp
 * (`attendee_not_in_org`, `not_organizer`, chưa kết nối / cần kết nối lại tài khoản Google của mình) có thông báo dễ hiểu ở
 * `CalendarErrorNotice`. Server Google trên connector kit (Spec 131) báo `account_not_connected` /
 * `account_reauth_required`; `user_account_not_connected` là mã của server cũ.
 */
import { useTranslation } from 'react-i18next';
import type { ApprovalView, MemberView } from '../../api/client';
import { useDirectory } from '../../api/useDirectory';

type ToolEffect = NonNullable<ApprovalView['tool_effect']>;
export type CalendarAction = 'create' | 'update' | 'delete';

const MEETING_TIMEZONE = 'Asia/Ho_Chi_Minh';
const CALENDAR_TOOL = /(?:^|[./:])personal_calendar_(create|update|delete)_event$/;

/** Effect này có phải tool Calendar cá nhân không (theo `tool_id` của Template hoặc tên tool ở máy chủ MCP). */
export function calendarAction(tool: ToolEffect | null | undefined): CalendarAction | null {
  if (!tool) return null;
  for (const name of [tool.tool_id, tool.remote_tool]) {
    const match = CALENDAR_TOOL.exec(name ?? '');
    if (match) return match[1] as CalendarAction;
  }
  return null;
}

/** `attendees` của tool là chuỗi JSON mảng email (MCP Google); chấp nhận cả mảng hoặc danh sách cách dấu phẩy. */
export function parseAttendees(value: unknown): string[] {
  if (Array.isArray(value)) return value.map(String).map((item) => item.trim()).filter(Boolean);
  if (typeof value !== 'string' || !value.trim()) return [];
  try {
    const parsed: unknown = JSON.parse(value);
    if (Array.isArray(parsed)) return parsed.map(String).map((item) => item.trim()).filter(Boolean);
  } catch {
    // không phải JSON: tách theo dấu phẩy
  }
  return value.split(/[,;\s]+/).map((item) => item.trim()).filter(Boolean);
}

const asText = (value: unknown) => (typeof value === 'string' ? value.trim() : '');
const isDateOnly = (value: string) => /^\d{4}-\d{2}-\d{2}$/.test(value);

function parseWhen(value: string): Date | null {
  if (!value) return null;
  const date = new Date(isDateOnly(value) ? `${value}T00:00:00+07:00` : value);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** Ngày giờ theo giờ Việt Nam; tiếng Việt dùng định dạng vi-VN, tiếng Anh dùng ngày/tháng 24 giờ (en-GB). */
export function formatMeetingWhen(start: string, end: string, language: string,
  labels: { allDay: string }): string {
  const locale = language.startsWith('en') ? 'en-GB' : 'vi-VN';
  const from = parseWhen(start);
  if (!from) return start;
  const day = new Intl.DateTimeFormat(locale, {
    weekday: 'long', day: '2-digit', month: '2-digit', year: 'numeric', timeZone: MEETING_TIMEZONE,
  });
  if (isDateOnly(start)) return `${day.format(from)} · ${labels.allDay}`;
  const time = new Intl.DateTimeFormat(locale, { hour: '2-digit', minute: '2-digit', hour12: false, timeZone: MEETING_TIMEZONE });
  const to = parseWhen(end);
  if (!to) return `${day.format(from)} · ${time.format(from)}`;
  const sameDay = day.format(from) === day.format(to);
  return sameDay
    ? `${day.format(from)} · ${time.format(from)}–${time.format(to)}`
    : `${day.format(from)} ${time.format(from)} – ${day.format(to)} ${time.format(to)}`;
}

/** Thời lượng theo phút giữa start/end (không tính được → null). */
export function meetingMinutes(start: string, end: string): number | null {
  const from = parseWhen(start);
  const to = parseWhen(end);
  if (!from || !to || isDateOnly(start)) return null;
  const minutes = Math.round((to.getTime() - from.getTime()) / 60000);
  return minutes > 0 ? minutes : null;
}

function useDuration() {
  const { t } = useTranslation();
  return (minutes: number) => {
    const hours = Math.floor(minutes / 60);
    const rest = minutes % 60;
    if (!hours) return t('meeting.minutes', { count: rest });
    if (!rest) return t('meeting.hours', { count: hours });
    return t('meeting.hoursMinutes', { hours, minutes: rest });
  };
}

/** Email → member theo `google_email` (không phân biệt hoa thường). */
function membersByGoogleEmail(members: Map<string, MemberView>): Map<string, MemberView> {
  const byEmail = new Map<string, MemberView>();
  for (const member of members.values()) {
    if (member.google_email) byEmail.set(member.google_email.toLowerCase(), member);
  }
  return byEmail;
}

function Attendees({ emails }: { emails: string[] }) {
  const { t } = useTranslation();
  const { members } = useDirectory();
  const byEmail = membersByGoogleEmail(members);
  return (
    <ul className="flex flex-wrap gap-1.5" aria-label={t('meeting.attendees')}>
      {emails.map((email) => {
        const member = byEmail.get(email.toLowerCase());
        return (
          <li key={email} title={email}
            className={`rounded-full border px-2 py-0.5 text-xs ${member ? 'border-[var(--border)] bg-[var(--background)]'
              : 'border-[var(--amber)]/50 text-[var(--amber)]'}`}>
            {member ? member.display_name : t('meeting.unknownAttendee', { email })}
          </li>
        );
      })}
    </ul>
  );
}

/** Thẻ cuộc họp; `args` = `payload.fields` của canonical payload (đúng đối số sẽ gửi khi duyệt). */
export function MeetingEffectCard({ action, args }: { action: CalendarAction; args: Record<string, unknown> }) {
  const { t, i18n } = useTranslation();
  const duration = useDuration();
  const summary = asText(args.summary);
  const start = asText(args.start);
  const end = asText(args.end);
  const location = asText(args.location);
  const description = asText(args.description);
  const eventId = asText(args.event_id);
  const attendees = parseAttendees(args.attendees);
  // Spec 057 §3: `add_meet_link` mặc định true khi tạo; khi sửa chỉ hiện nếu đối số nói rõ.
  const meet = args.add_meet_link === undefined ? (action === 'create' ? true : null) : args.add_meet_link === true
    || args.add_meet_link === 'true';
  const when = start ? formatMeetingWhen(start, end, i18n.language ?? 'vi', { allDay: t('meeting.allDay') }) : '';
  const minutes = start && end ? meetingMinutes(start, end) : null;
  const row = 'grid grid-cols-[108px,1fr] gap-2 border-t border-[var(--border)] py-2 text-xs';
  const label = 'text-xs text-[var(--muted-foreground)]';

  return (
    <section aria-label={t(`meeting.title.${action}`)} data-testid="meeting-card"
      className="rounded-xl border border-[var(--border)] bg-[var(--secondary)] px-3.5 py-2">
      <div className="flex items-center justify-between gap-2 py-1.5 text-xs text-[var(--muted-foreground)]">
        <span className="font-medium">{t(`meeting.title.${action}`)}</span>
        {eventId && action !== 'create' && <span className="mono truncate" title={eventId}>{eventId}</span>}
      </div>
      {action === 'delete' ? (
        <p className="border-t border-[var(--border)] py-2 text-xs">
          {summary ? t('meeting.deleteNamed', { title: summary }) : t('meeting.deleteBody')}
        </p>
      ) : (
        <>
          {action === 'update' && (
            <p className="border-t border-[var(--border)] py-2 text-xs text-[var(--muted-foreground)]">{t('meeting.updateIntro')}</p>
          )}
          {(summary || action === 'create') && (
            <div className={row}>
              <span className={label}>{t(action === 'update' ? 'meeting.newTitle' : 'meeting.summary')}</span>
              <span className="font-semibold" data-testid="meeting-title">{summary || t('meeting.untitled')}</span>
            </div>
          )}
          {when && (
            <div className={row}>
              <span className={label}>{t(action === 'update' ? 'meeting.newWhen' : 'meeting.when')}</span>
              <span data-testid="meeting-when">
                {when}
                {minutes !== null && <span className="text-[var(--muted-foreground)]"> · {duration(minutes)}</span>}
              </span>
            </div>
          )}
          {attendees.length > 0 && (
            <div className={row}>
              <span className={label}>{t(action === 'update' ? 'meeting.newAttendees' : 'meeting.attendees')}</span>
              <Attendees emails={attendees} />
            </div>
          )}
          {location && (
            <div className={row}>
              <span className={label}>{t(action === 'update' ? 'meeting.newLocation' : 'meeting.location')}</span>
              <span className="break-words">{location}</span>
            </div>
          )}
          {description && (
            <div className={row}>
              <span className={label}>{t(action === 'update' ? 'meeting.newDescription' : 'meeting.description')}</span>
              <span className="whitespace-pre-wrap break-words">{description}</span>
            </div>
          )}
          {meet !== null && (
            <div className={row}>
              <span className={label}>Google Meet</span>
              <span data-testid="meeting-meet">{t(meet ? 'meeting.meetLink' : 'meeting.noMeetLink')}</span>
            </div>
          )}
        </>
      )}
      <p className="border-t border-[var(--border)] py-2 text-xs text-[var(--muted-foreground)]">
        {t(`meeting.footer.${action}`)}
      </p>
    </section>
  );
}

const CALENDAR_ERRORS = [
  'attendee_not_in_org', 'not_organizer', 'user_account_not_connected', 'account_not_connected', 'account_reauth_required',
] as const;
type CalendarErrorCode = typeof CALENDAR_ERRORS[number];
const CONNECT_CODES: ReadonlySet<CalendarErrorCode> = new Set([
  'user_account_not_connected', 'account_not_connected', 'account_reauth_required',
]);

/** Mã lỗi của luồng họp trong `code` của ApiError hoặc trong lý do/kết quả của effect (chuỗi tự do); khớp nguyên mã
 * (`account_not_connected` không khớp `connector_account_not_connected`). */
export function calendarErrorCode(...values: (string | null | undefined)[]): CalendarErrorCode | null {
  for (const value of values) {
    const found = value ? CALENDAR_ERRORS.find((code) => new RegExp(`(^|[^a-z_])${code}($|[^a-z_])`).test(value)) : undefined;
    if (found) return found;
  }
  return null;
}

/** Thông báo dễ hiểu cho lỗi của luồng họp; chưa kết nối Google Calendar → dẫn tới Cài đặt › Kết nối. */
export function CalendarErrorNotice({ code }: { code: CalendarErrorCode }) {
  const { t } = useTranslation();
  return (
    <p role="alert" data-testid="calendar-error"
      className="rounded-lg border border-[var(--red)]/30 bg-[var(--red-soft)] px-3 py-2 text-xs text-[var(--foreground)]">
      {t(`meeting.errors.${code}`)}
      {CONNECT_CODES.has(code) && (
        <> <a href="/settings/connectors" className="font-medium link">
          {t('meeting.errors.connectLink')}
        </a></>
      )}
    </p>
  );
}
