import type { CreateRoutineCommand, RoutineView } from '../../api/client';
import { userTimeZone } from '../../lib/locale';

/** Spec 165 §1: bốn dạng lịch của routine (cùng tên với API). */
export type RoutineFrequency = 'daily' | 'hourly' | 'monthly' | 'once';
export const FREQUENCIES: RoutineFrequency[] = ['daily', 'hourly', 'monthly', 'once'];
export const MAX_TIMES_PER_DAY = 6;
/** Spec 063 §3 (C4): ngày trong tuần theo ISO (1 = thứ Hai … 7 = Chủ nhật); rỗng/null = mọi ngày. */
export const WEEKDAYS = [1, 2, 3, 4, 5, 6, 7];

/** Bản nháp của form: giờ là danh sách (lịch hằng ngày có tới 6 giờ), field riêng của mọi dạng lịch giữ sẵn để đổi qua lại. */
export interface RoutineDraft {
  agent_id: string;
  task_content: string;
  frequency: RoutineFrequency;
  times: string[];
  timezone: string;
  weekdays: number[] | null;
  every_hours: number;
  until_time: string;
  month_day: number;
  run_on: string;
  ends_on: string;
  enabled: boolean;
}

export function toggleWeekday(current: number[] | null | undefined, day: number): number[] | null {
  const set = new Set(current ?? []);
  if (set.has(day)) set.delete(day); else set.add(day);
  const days = [...set].sort((a, b) => a - b);
  return days.length === 0 || days.length === 7 ? null : days;
}

/** Ngày địa phương YYYY-MM-DD (input type=date). */
export function localDate(date: Date): string {
  const pad = (value: number) => String(value).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export function emptyDraft(agentId: string, today: Date = new Date()): RoutineDraft {
  // Lịch một lần mặc định là ngày mai: giờ mặc định của hôm nay có thể đã qua.
  const tomorrow = new Date(today.getFullYear(), today.getMonth(), today.getDate() + 1);
  return {
    // Spec 140 §8c: lịch mới theo múi giờ của người dùng (đã chọn ở Tùy chọn, không thì của trình duyệt).
    agent_id: agentId, task_content: '', frequency: 'daily', times: ['09:00'], timezone: userTimeZone(),
    weekdays: null, every_hours: 2, until_time: '', month_day: today.getDate(), run_on: localDate(tomorrow), ends_on: '',
    enabled: false,
  };
}

export function draftFromRoutine(routine: RoutineView, today: Date = new Date()): RoutineDraft {
  const base = emptyDraft(routine.agent_id, today);
  return {
    ...base, task_content: routine.task_content, frequency: routine.frequency ?? 'daily',
    times: routine.schedule.split(',').map(time => time.trim()).filter(Boolean), timezone: routine.timezone,
    weekdays: routine.weekdays ?? null, every_hours: routine.every_hours ?? base.every_hours,
    until_time: routine.until_time ?? '', month_day: routine.month_day ?? base.month_day,
    run_on: routine.run_on ?? base.run_on, ends_on: routine.ends_on ?? '', enabled: routine.enabled,
  };
}

/** Giờ hợp lệ, tăng dần, không trùng (server chuẩn hóa giống vậy). */
export function cleanTimes(times: string[]): string[] {
  return [...new Set(times.map(time => time.trim()).filter(time => /^([01]\d|2[0-3]):[0-5]\d$/.test(time)))].sort();
}

/** Bản nháp → body của POST/PATCH: chỉ field của dạng lịch đang chọn, field của dạng khác gửi null (PATCH xóa giá trị). */
export function commandFromDraft(draft: RoutineDraft): CreateRoutineCommand {
  const times = cleanTimes(draft.times);
  const repeating = draft.frequency !== 'once';
  return {
    agent_id: draft.agent_id, task_content: draft.task_content.trim(), timezone: draft.timezone.trim(),
    frequency: draft.frequency,
    schedule: draft.frequency === 'daily' ? times.join(',') : (times[0] ?? ''),
    weekdays: draft.frequency === 'daily' || draft.frequency === 'hourly' ? draft.weekdays : null,
    every_hours: draft.frequency === 'hourly' ? draft.every_hours : null,
    until_time: draft.frequency === 'hourly' && draft.until_time ? draft.until_time : null,
    month_day: draft.frequency === 'monthly' ? draft.month_day : null,
    run_on: draft.frequency === 'once' ? draft.run_on : null,
    ends_on: repeating && draft.ends_on ? draft.ends_on : null,
    enabled: draft.enabled,
  };
}

type Translate = (key: string, options?: Record<string, unknown>) => string;

type ScheduleShape = Pick<RoutineView, 'schedule' | 'timezone' | 'weekdays' | 'frequency' | 'every_hours' | 'until_time'
  | 'month_day' | 'run_on' | 'ends_on'>;

/** Lịch bằng lời theo ngôn ngữ giao diện (danh sách và xem trước trong form). */
export function describeSchedule(routine: ScheduleShape, t: Translate, formatDate: (iso: string) => string): string {
  const times = routine.schedule.split(',').join(', ');
  const days = routine.weekdays?.length ? routine.weekdays.map(day => t(`routinePanel.weekday${day}`)).join(', ') : null;
  let text: string;
  switch (routine.frequency ?? 'daily') {
    case 'hourly':
      text = t(routine.until_time ? 'routinePanel.describe.hourlyWindow' : 'routinePanel.describe.hourly', {
        hours: routine.every_hours, start: routine.schedule, end: routine.until_time });
      if (days) text += ` · ${days}`;
      break;
    case 'monthly':
      text = t((routine.month_day ?? 1) > 28 ? 'routinePanel.describe.monthlyLate' : 'routinePanel.describe.monthly', {
        day: routine.month_day, time: routine.schedule });
      break;
    case 'once':
      text = t('routinePanel.describe.once', { date: routine.run_on ? formatDate(routine.run_on) : '', time: routine.schedule });
      break;
    default:
      text = days ? t('routinePanel.describe.weekly', { days, times }) : t('routinePanel.describe.daily', { times });
  }
  if (routine.ends_on && routine.frequency !== 'once') text += ` · ${t('routinePanel.describe.until', { date: formatDate(routine.ends_on) })}`;
  return `${text} · ${routine.timezone}`;
}

/** URL đầy đủ của webhook (API cùng origin với web) và lệnh curl mẫu cho hệ thống bên ngoài. */
export function webhookUrl(path: string, origin: string = window.location.origin): string {
  return `${origin}${path}`;
}

export function curlExample(url: string, key: string): string {
  return `curl -X POST '${url}' \\\n  -H 'Authorization: Bearer ${key}' \\\n  -H 'Content-Type: application/json' \\\n  -d '{"note": "..."}'`;
}
