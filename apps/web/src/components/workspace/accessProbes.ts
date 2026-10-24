/**
 * Quyền của thanh bên (mục Quản trị, Tickets) và tiện ích số ticket. Tách khỏi `AdminView`/`TicketsView` để App dùng được
 * mà không kéo cả màn đó vào bundle đầu (hai màn này tải muộn qua `React.lazy`). Quyền đọc từ `GET /me/access` (Spec 140
 * PR 8b), không gọi thử route rồi xem 403.
 */
import { useAccessFlag } from '../../api/useAccess';

type AccessState = 'unknown' | 'yes' | 'no';
const state = (flag: boolean | null): AccessState => (flag === null ? 'unknown' : flag ? 'yes' : 'no');

/** Mục "Quản trị" chỉ hiện khi có `admin.view` (Spec 013 §5). */
export function useAdminAccess(devUser: string): boolean {
  return useAdminAccessState(devUser) === 'yes';
}

/** Như `useAdminAccess` nhưng phân biệt "chưa biết" (đang đọc) với "không có quyền": người có quyền Quản trị chỉ dùng
 *  một màn Quản trị, nên App chỉ chuyển hướng khi đã chắc chắn (không nháy các trang khác lúc đang đọc). */
export function useAdminAccessState(devUser: string): AccessState {
  return state(useAccessFlag(devUser, 'admin'));
}

export function useTicketAccess(devUser: string): boolean {
  return useTicketAccessState(devUser) === 'yes';
}

/** Trang Tickets (gửi hoặc xử lý ticket): "chưa biết" khi đang đọc, để App chỉ hiện "không có quyền" khi đã chắc. */
export function useTicketAccessState(devUser: string): AccessState {
  return state(useAccessFlag(devUser, 'tickets'));
}

/** Số ticket từ `T-n` (target_ref của thông báo ticket); null khi không phải số ticket. */
export function ticketNumber(ref: string): number | null {
  const match = /^T-(\d+)$/i.exec(ref.trim());
  return match ? Number(match[1]) : null;
}
