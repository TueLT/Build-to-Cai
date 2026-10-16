/**
 * Nhả dần chữ đang stream (Spec 021): chữ về theo cục (worker gom ~100 ms một lần), hiện nguyên cục thì nhìn như giật.
 * Mỗi khung hình nhả thêm vài ký tự, tốc độ theo phần còn chờ: còn nhiều thì nhanh, sao cho phần chờ hết sau khoảng
 * `LAG_MS`. Tốc độ được làm mượt qua các khung hình để không nhanh-chậm theo nhịp cục chữ tới. Hàm thuần, không đọc giờ.
 */

/** Phần đang chờ được nhả hết sau khoảng này (khi còn stream). */
export const REVEAL_LAG_MS = 500;
/** Stream đã xong: nhả nốt nhanh hơn. */
export const REVEAL_DONE_LAG_MS = 250;
/** Thời hằng làm mượt tốc độ giữa các khung hình. */
export const REVEAL_RATE_SMOOTH_MS = 120;
/**
 * Tốc độ tối thiểu (ký tự/ms) khi còn chữ chờ. Tốc độ theo phần chờ giảm dần khi phần chờ ngắn lại, nên đuôi chạy bằng
 * mức này: ~1 ký tự mỗi khung hình 60 Hz để đuôi không bò chậm dần. Đã xong thì nhanh hơn.
 */
export const REVEAL_MIN_RATE = 0.06;
export const REVEAL_DONE_MIN_RATE = 0.25;
/** Một khung hình dài hơn mức này (tab ẩn, máy treo): hiện hết, không nhả bù cả đoạn dài. */
export const REVEAL_STALL_MS = 1000;
/** Khung hình dài (máy chậm) chỉ tính tối đa khoảng này, tránh nhảy cả cụm. */
const MAX_FRAME_MS = 64;

export interface RevealState {
  /** Số đơn vị UTF-16 đã hiện. */
  shown: number;
  /** Phần lẻ ký tự dồn sang khung hình sau. */
  carry: number;
  /** Tốc độ hiện hành (ký tự/ms); `null` khi chưa có khung hình nào. */
  rate: number | null;
}

export const initialReveal = (): RevealState => ({ shown: 0, carry: 0, rate: null });

// Dấu kết hợp, ZWJ, bộ chọn biến thể: luôn đi cùng ký tự đứng trước.
const JOINER = /[\p{M}‍︎️]/u;

/** Lùi/tiến `index` để không cắt giữa một ký tự hiển thị (cặp surrogate, chữ + dấu kết hợp). */
export function snapToBoundary(text: string, index: number): number {
  let at = Math.max(0, Math.min(text.length, index));
  while (at < text.length) {
    const code = text.charCodeAt(at);
    const lowSurrogate = code >= 0xdc00 && code <= 0xdfff;
    if (lowSurrogate || JOINER.test(text[at])) at += 1;
    else break;
  }
  return at;
}

/**
 * Một khung hình: `target` là toàn bộ chữ đã nhận, `dt` là ms từ khung hình trước, `done` là stream đã kết thúc.
 * Chữ nhận về chỉ dài thêm; nếu `target` ngắn hơn phần đã hiện (stream mới) thì bắt đầu lại.
 */
export function revealStep(state: RevealState, target: string, dt: number, done: boolean): RevealState {
  const shown = Math.min(state.shown, target.length);
  const backlog = target.length - shown;
  if (backlog <= 0) return { shown, carry: 0, rate: state.rate };
  if (dt >= REVEAL_STALL_MS) return { shown: target.length, carry: 0, rate: null };
  const frame = Math.max(0, Math.min(dt, MAX_FRAME_MS));
  const lag = done ? REVEAL_DONE_LAG_MS : REVEAL_LAG_MS;
  const floor = done ? REVEAL_DONE_MIN_RATE : REVEAL_MIN_RATE;
  const wanted = Math.max(floor, backlog / lag);
  // Khung hình đầu dùng luôn tốc độ mong muốn; sau đó đuổi theo dần. Đã xong thì không chậm hơn mức mong muốn.
  const smoothed = state.rate === null ? wanted
    : state.rate + (wanted - state.rate) * (1 - Math.exp(-frame / REVEAL_RATE_SMOOTH_MS));
  const rate = Math.max(floor, done ? Math.max(smoothed, wanted) : smoothed);
  const amount = rate * frame + state.carry;
  const step = Math.floor(amount);
  if (step <= 0) return { shown, carry: amount, rate };
  const next = snapToBoundary(target, Math.min(target.length, shown + step));
  return { shown: next, carry: next >= target.length ? 0 : amount - step, rate };
}
