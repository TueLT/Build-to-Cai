/**
 * Mục dùng được của người dùng (Spec 140 §11, PR 8b): một lần `GET /me/access` cho mọi nơi ẩn/hiện mục (thanh bên,
 * Cài đặt, Kết nối, Thành viên), thay các lần gọi thử trả 403 lúc mở app (console không còn lỗi, bớt 6–8 request).
 * Cờ chỉ để ẩn/hiện; route vẫn tự kiểm quyền.
 */
import { getAccess, type AccessView } from './client';
import { useApiResource } from './useApiResource';

export type AccessFlag = keyof AccessView;

/* Nhiều nơi cùng hỏi lúc mở app: dùng chung một request đang chạy (không gắn signal của nơi gọi nào, một nơi unmount
   không làm hỏng nơi khác; useApiResource bỏ qua kết quả của nơi đã unmount). */
const inflight = new Map<string, Promise<AccessView>>();

function readAccess(devUser: string): Promise<AccessView> {
  const pending = inflight.get(devUser);
  if (pending) return pending;
  const request = getAccess({ devUser }).finally(() => { inflight.delete(devUser); });
  inflight.set(devUser, request);
  return request;
}

/** Test: mỗi test bắt đầu không có request đang chạy của test trước. */
export function clearAccessReads(): void {
  inflight.clear();
}

export function useAccess(devUser: string) {
  return useApiResource(() => readAccess(devUser), [devUser], undefined, `me:access:${devUser}`);
}

/** Cờ đã biết thì true/false; đang đọc thì null. Lỗi (mạng, 5xx) = false: ẩn mục, không đoán là có quyền. */
export function useAccessFlag(devUser: string, flag: AccessFlag): boolean | null {
  const access = useAccess(devUser);
  if (access.data) return access.data[flag];
  return access.loading ? null : false;
}
