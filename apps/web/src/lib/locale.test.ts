import { afterEach, describe, expect, it, vi } from 'vitest';
import { calendarDay, calendarDaysBetween, clockTime, dateOptions, formatDateTime, setUserTimeZone, timeZoneOffsetLabel,
  userTimeZone } from './locale';

/** Spec 140 §8c (ST-3): ngày giờ của app theo múi giờ người dùng chọn, không theo múi giờ của máy. */
describe('múi giờ hiển thị', () => {
  afterEach(() => setUserTimeZone(null));

  it('đã chọn thì mọi định dạng theo múi giờ đó; bỏ chọn thì về múi giờ của trình duyệt', () => {
    // 23:30 UTC ngày 21/10 là 08:30 ngày 22/10 ở Tokyo và 19:30 ngày 21/10 ở New York.
    const moment = new Date(Date.UTC(2026, 9, 21, 23, 30));
    setUserTimeZone('Asia/Tokyo');
    expect(userTimeZone()).toBe('Asia/Tokyo');
    expect(clockTime(moment)).toBe('08:30');
    expect(calendarDay(moment)).toBe('2026-10-22');
    expect(dateOptions({ hour: '2-digit' })).toEqual({ hour: '2-digit', timeZone: 'Asia/Tokyo' });
    expect(formatDateTime(moment.toISOString(), 'en')).toContain('08:30');
    setUserTimeZone('America/New_York');
    expect([clockTime(moment), calendarDay(moment)]).toEqual(['19:30', '2026-10-21']);
    expect(calendarDaysBetween(moment, new Date(Date.UTC(2026, 9, 22, 12)))).toBe(1);
    setUserTimeZone('');
    expect(dateOptions()).toEqual({});
    expect(userTimeZone()).toBe(Intl.DateTimeFormat().resolvedOptions().timeZone);
  });

  it('tên trình duyệt không biết thì bỏ qua (về múi giờ trình duyệt); nhãn độ lệch UTC', () => {
    setUserTimeZone('Mars/Olympus');
    expect(dateOptions()).toEqual({});
    expect(timeZoneOffsetLabel('Asia/Tokyo')).toBe('UTC+9');
    expect(timeZoneOffsetLabel('Asia/Kolkata')).toBe('UTC+5:30');
    expect(timeZoneOffsetLabel('UTC')).toBe('UTC');
    expect(timeZoneOffsetLabel('Not/AZone')).toBe('');
  });

  it('ICU trả "GMT+0" cho UTC (Windows) thì nhãn vẫn là "UTC"', () => {
    const parts = vi.spyOn(Intl.DateTimeFormat.prototype, 'formatToParts');
    parts.mockReturnValue([{ type: 'timeZoneName', value: 'GMT+0' }]);
    expect(timeZoneOffsetLabel('UTC')).toBe('UTC');
    parts.mockReturnValue([{ type: 'timeZoneName', value: 'GMT-3:30' }]);
    expect(timeZoneOffsetLabel('America/St_Johns')).toBe('UTC−3:30');
  });
});
