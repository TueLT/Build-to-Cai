/**
 * So sánh sâu dữ liệu JSON đọc từ API (object, mảng, giá trị nguyên thủy). Dùng để giữ nguyên reference cũ khi lần đọc
 * lại trả về đúng dữ liệu đang hiển thị: event SSE làm đọc lại rất nhiều nguồn, phần lớn không đổi; nếu set state bằng
 * object mới thì mọi `useMemo`/component phía dưới tính lại và render lại vô ích (lag khi agent đang chạy).
 */
export function sameData(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) return true;
  if (typeof a !== 'object' || typeof b !== 'object' || a === null || b === null) return false;
  if (Array.isArray(a)) {
    if (!Array.isArray(b) || a.length !== b.length) return false;
    for (let index = 0; index < a.length; index += 1) if (!sameData(a[index], b[index])) return false;
    return true;
  }
  if (Array.isArray(b)) return false;
  const left = a as Record<string, unknown>;
  const right = b as Record<string, unknown>;
  const keys = Object.keys(left);
  if (keys.length !== Object.keys(right).length) return false;
  for (const key of keys) {
    if (!Object.prototype.hasOwnProperty.call(right, key) || !sameData(left[key], right[key])) return false;
  }
  return true;
}

/** Giá trị cho `setState(prev => …)`: dữ liệu mới bằng dữ liệu cũ thì trả lại chính object cũ (React bỏ qua render). */
export function keepIfSame<T>(previous: T, next: T): T {
  return sameData(previous, next) ? previous : next;
}

/** Danh sách đọc lại: phần tử không đổi (cùng khóa, cùng nội dung) giữ object cũ; cả danh sách không đổi thì trả lại
 * chính mảng cũ. Nhờ vậy chỉ mục thật sự đổi mới có reference mới (component memo theo mục bỏ qua mục còn lại). */
export function reuseItems<T>(previous: readonly T[], next: readonly T[], keyOf: (item: T) => string): T[] {
  const old = new Map(previous.map((item) => [keyOf(item), item]));
  let changed = previous.length !== next.length;
  const merged = next.map((item, index) => {
    const before = old.get(keyOf(item));
    if (before !== undefined && sameData(before, item)) {
      if (previous[index] !== before) changed = true;
      return before;
    }
    changed = true;
    return item;
  });
  return changed ? merged : previous as T[];
}

/** Như `reuseItems` cho bản ghi theo id (vd. run theo `run_id`). */
export function reuseRecord<T>(previous: Record<string, T>, next: Record<string, T>): Record<string, T> {
  const keys = Object.keys(next);
  let changed = keys.length !== Object.keys(previous).length;
  const merged: Record<string, T> = {};
  for (const key of keys) {
    const before = previous[key];
    if (before !== undefined && sameData(before, next[key])) merged[key] = before;
    else { merged[key] = next[key]; changed = true; }
  }
  return changed ? merged : previous;
}

/** Bằng nhau theo nghĩa JSON (như so `JSON.stringify(a) === JSON.stringify(b)` nhưng không tạo chuỗi và không phụ thuộc thứ
 * tự key): trường `undefined` coi như không có; `undefined` trong mảng coi như `null`. Dùng cho "form đã sửa chưa". */
export function sameJson(a: unknown, b: unknown): boolean {
  if (a === undefined) a = null;
  if (b === undefined) b = null;
  if (a === b) return true;
  if (typeof a !== 'object' || typeof b !== 'object' || a === null || b === null) return false;
  if (Array.isArray(a) || Array.isArray(b)) {
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
    return a.every((item, index) => sameJson(item, b[index]));
  }
  const left = a as Record<string, unknown>;
  const right = b as Record<string, unknown>;
  const keys = (record: Record<string, unknown>) => Object.keys(record).filter((key) => record[key] !== undefined);
  const leftKeys = keys(left);
  if (leftKeys.length !== keys(right).length) return false;
  return leftKeys.every((key) => right[key] !== undefined && sameJson(left[key], right[key]));
}
