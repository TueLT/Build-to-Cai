import { describe, expect, it } from 'vitest';
import { toggleWeekday } from './RoutinePanel';
import { cleanTimes, commandFromDraft, curlExample, describeSchedule, draftFromRoutine, emptyDraft } from './routineSchedule';
import type { RoutineView } from '../../api/client';

/** Spec 063 §3 (C4): ngày trong tuần của routine — ISO 1 = thứ Hai … 7 = Chủ nhật; rỗng hoặc đủ 7 ngày = mọi ngày (null). */
describe('toggleWeekday', () => {
  it('bật/tắt từng ngày, giữ thứ tự tăng', () => {
    expect(toggleWeekday(null, 3)).toEqual([3]);
    expect(toggleWeekday([3], 1)).toEqual([1, 3]);
    expect(toggleWeekday([1, 3], 3)).toEqual([1]);
  });

  it('bỏ hết hoặc chọn đủ 7 ngày = mọi ngày', () => {
    expect(toggleWeekday([5], 5)).toBeNull();
    expect(toggleWeekday([1, 2, 3, 4, 5, 6], 7)).toBeNull();
  });
});

const t = (key: string, options?: Record<string, unknown>) => `${key}${options ? JSON.stringify(options) : ''}`;
const day = (iso: string) => `d(${iso})`;
const TODAY = new Date(2026, 9, 21);

/** Spec 165 §1: form gửi đúng field của dạng lịch đang chọn; field của dạng khác là null (PATCH xóa giá trị cũ). */
describe('commandFromDraft', () => {
  it('lịch hằng ngày gửi các giờ đã sắp, không trùng', () => {
    const draft = { ...emptyDraft('agent-a', TODAY), task_content: '  Tổng hợp  ', times: ['17:00', '08:00', '08:00', ''], ends_on: '2026-12-31' };
    expect(commandFromDraft(draft)).toMatchObject({ frequency: 'daily', schedule: '08:00,17:00', task_content: 'Tổng hợp',
      every_hours: null, month_day: null, run_on: null, ends_on: '2026-12-31' });
    expect(cleanTimes(['25:00', '09:00'])).toEqual(['09:00']);
  });

  it('theo giờ, hằng tháng, một lần chỉ mang field của mình', () => {
    const base = { ...emptyDraft('agent-a', TODAY), task_content: 'x', times: ['08:00', '12:00'], weekdays: [1, 2] };
    expect(commandFromDraft({ ...base, frequency: 'hourly', every_hours: 3, until_time: '17:00' })).toMatchObject({
      schedule: '08:00', every_hours: 3, until_time: '17:00', weekdays: [1, 2], month_day: null });
    expect(commandFromDraft({ ...base, frequency: 'monthly', month_day: 31 })).toMatchObject({
      schedule: '08:00', month_day: 31, weekdays: null, every_hours: null, until_time: null });
    expect(commandFromDraft({ ...base, frequency: 'once', run_on: '2026-10-22', ends_on: '2026-12-31' })).toMatchObject({
      run_on: '2026-10-22', ends_on: null, weekdays: null });
  });

  it('lịch một lần mặc định là ngày mai (qua cả cuối tháng)', () => {
    expect(emptyDraft('agent-a', TODAY).run_on).toBe('2026-10-22');
    expect(emptyDraft('agent-a', new Date(2026, 9, 31)).run_on).toBe('2026-11-01');
  });

  it('dựng lại bản nháp từ routine đã lưu', () => {
    const routine = { routine_id: 'r1', creator_ref: 'u', agent_id: 'agent-a', task_content: 'x', schedule: '08:00,17:00',
      timezone: 'Asia/Ho_Chi_Minh', frequency: 'daily', enabled: true, version: 2, weekdays: [1, 2, 3, 4, 5] } as RoutineView;
    expect(draftFromRoutine(routine, TODAY)).toMatchObject({ times: ['08:00', '17:00'], weekdays: [1, 2, 3, 4, 5], frequency: 'daily' });
  });
});

describe('describeSchedule', () => {
  const base = { schedule: '08:00', timezone: 'Asia/Ho_Chi_Minh', weekdays: null, every_hours: null, until_time: null,
    month_day: null, run_on: null, ends_on: null } as const;
  it('nói lịch bằng lời theo dạng', () => {
    expect(describeSchedule({ ...base, frequency: 'daily', schedule: '08:00,17:00', weekdays: [1, 2] }, t, day))
      .toBe('routinePanel.describe.weekly{"days":"routinePanel.weekday1, routinePanel.weekday2","times":"08:00, 17:00"} · Asia/Ho_Chi_Minh');
    expect(describeSchedule({ ...base, frequency: 'hourly', every_hours: 2, until_time: '18:00' }, t, day))
      .toContain('routinePanel.describe.hourlyWindow');
    expect(describeSchedule({ ...base, frequency: 'monthly', month_day: 31, ends_on: '2027-06-30' }, t, day))
      .toContain('routinePanel.describe.monthlyLate');
    expect(describeSchedule({ ...base, frequency: 'monthly', month_day: 31, ends_on: '2027-06-30' }, t, day))
      .toContain('routinePanel.describe.until{"date":"d(2027-06-30)"}');
    expect(describeSchedule({ ...base, frequency: 'once', run_on: '2026-10-22', ends_on: '2026-12-31' }, t, day))
      .toBe('routinePanel.describe.once{"date":"d(2026-10-22)","time":"08:00"} · Asia/Ho_Chi_Minh');
  });
});

describe('curlExample', () => {
  it('gửi khóa trong header Bearer và body JSON', () => {
    const text = curlExample('https://cai.example/api/v1/hooks/routines/r1', 'cai_rt_abc');
    expect(text).toContain("-H 'Authorization: Bearer cai_rt_abc'");
    expect(text).toContain("curl -X POST 'https://cai.example/api/v1/hooks/routines/r1'");
  });
});
