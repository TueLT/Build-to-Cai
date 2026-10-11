import { describe, expect, it } from 'vitest';
import { toggleWeekday } from './RoutinePanel';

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
