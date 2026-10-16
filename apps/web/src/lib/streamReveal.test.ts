import { describe, expect, it } from 'vitest';
import { REVEAL_STALL_MS, initialReveal, revealStep, snapToBoundary, type RevealState } from './streamReveal';

/** Chạy `frames` khung hình 16ms trên cùng `target`; trả trạng thái cuối và số ký tự nhả mỗi khung hình. */
function run(target: string, frames: number, done = false, start: RevealState = initialReveal()) {
  let state = start;
  const steps: number[] = [];
  for (let index = 0; index < frames; index += 1) {
    const next = revealStep(state, target, 16, done);
    steps.push(next.shown - state.shown);
    state = next;
  }
  return { state, steps };
}

describe('revealStep', () => {
  it('nhả dần theo khung hình, không hiện nguyên cục chữ ngay', () => {
    const { state, steps } = run('x'.repeat(60), 1);
    expect(state.shown).toBeGreaterThan(0);
    expect(state.shown).toBeLessThan(10);
    expect(steps[0]).toBe(state.shown);
  });

  it('nhả hết phần chờ sau khoảng vài trăm ms, không vượt quá chữ đã nhận', () => {
    const target = 'x'.repeat(60);
    const { state } = run(target, 60);
    expect(state.shown).toBe(target.length);
    expect(run(target, 200).state.shown).toBe(target.length);
  });

  it('cục chữ tới đều đặn: mỗi khung hình nhả vài ký tự, không có khung hình nhảy cả cụm', () => {
    // Giống worker: ~35 ký tự mỗi ~117ms (7 khung hình).
    let target = '';
    let state = initialReveal();
    const steps: number[] = [];
    for (let chunk = 0; chunk < 30; chunk += 1) {
      target += 'y'.repeat(35);
      for (let frame = 0; frame < 7; frame += 1) {
        const next = revealStep(state, target, 16.7, false);
        steps.push(next.shown - state.shown);
        state = next;
      }
    }
    const steady = steps.slice(20);
    expect(Math.max(...steady)).toBeLessThanOrEqual(12);
    // Không khựng: gần như khung hình nào cũng có chữ mới.
    expect(steady.filter((step) => step === 0).length).toBeLessThan(steady.length / 10);
  });

  it('stream xong thì nhả nốt nhanh hơn', () => {
    const target = 'z'.repeat(200);
    const streaming = run(target, 10).state.shown;
    const done = run(target, 10, true).state.shown;
    expect(done).toBeGreaterThan(streaming);
    expect(run(target, 30, true).state.shown).toBe(target.length);
  });

  it('khung hình quá dài (tab ẩn) thì hiện hết luôn', () => {
    const next = revealStep(initialReveal(), 'abc def ghi', REVEAL_STALL_MS, false);
    expect(next.shown).toBe(11);
  });

  it('chữ nhận về ngắn hơn phần đã hiện (stream mới) thì bắt đầu từ chữ mới', () => {
    const next = revealStep({ shown: 50, carry: 0, rate: 1 }, 'ab', 16, false);
    expect(next.shown).toBeLessThanOrEqual(2);
  });
});

describe('snapToBoundary', () => {
  it('không cắt giữa chữ và dấu kết hợp (tiếng Việt dạng NFD)', () => {
    const text = 'Việt';
    expect(snapToBoundary(text, 3)).toBe(5);
  });

  it('không cắt giữa cặp surrogate (emoji)', () => {
    const text = 'a😀b';
    expect(snapToBoundary(text, 2)).toBe(3);
  });
});
