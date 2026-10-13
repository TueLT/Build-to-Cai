/**
 * Hook thăm dò quyền cho thanh bên (mục Quản trị, Tickets) và tiện ích số ticket. Tách khỏi `AdminView`/`TicketsView`
 * để App dùng được mà không kéo cả màn đó vào bundle đầu (hai màn này tải muộn qua `React.lazy`).
 */
import { getAdminOverview, listTickets } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';

/**
 * Quyền xem trang Quản trị: `checking` khi đang thử, `denied` khi API trả 403, `error` khi lỗi khác (để màn Quản trị
 * tự hiện lỗi và nút tải lại).
 */
export type AdminAccess = 'checking' | 'allowed' | 'denied' | 'error';

/** Thử GET /admin/overview cho danh tính đang chọn (Spec 013 §5). */
export function useAdminAccessState(devUser: string): AdminAccess {
  const probe = useApiResource((signal) => getAdminOverview({ devUser, signal }).then(() => true), [devUser]);
  if (probe.data === true) return 'allowed';
  if (probe.error) return probe.error.status === 403 ? 'denied' : 'error';
  return 'checking';
}

/** Mục "Quản trị" chỉ hiện khi API cho phép (Spec 013 §5): thử GET /admin/overview, 403 thì ẩn. */
export function useAdminAccess(devUser: string): boolean {
  return useAdminAccessState(devUser) === 'allowed';
}

export function useTicketAccess(devUser: string): boolean {
  const probe = useApiResource((signal) => listTickets({ devUser, signal })
    .then((list) => list.can_create || list.can_manage).catch(() => false), [devUser], undefined, `tickets:access:${devUser}`);
  return probe.data === true;
}

/** Số ticket từ `T-n` (target_ref của thông báo ticket); null khi không phải số ticket. */
export function ticketNumber(ref: string): number | null {
  const match = /^T-(\d+)$/i.exec(ref.trim());
  return match ? Number(match[1]) : null;
}
