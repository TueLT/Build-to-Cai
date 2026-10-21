/**
 * Hook thăm dò quyền cho thanh bên (mục Quản trị, Tickets) và tiện ích số ticket. Tách khỏi `AdminView`/`TicketsView`
 * để App dùng được mà không kéo cả màn đó vào bundle đầu (hai màn này tải muộn qua `React.lazy`).
 */
import { getAdminOverview, listTickets } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';

/** Mục "Quản trị" chỉ hiện khi API cho phép (Spec 013 §5): thử GET /admin/overview, 403 thì ẩn. */
export function useAdminAccess(devUser: string): boolean {
  return useAdminAccessState(devUser) === 'yes';
}

/** Như `useAdminAccess` nhưng phân biệt "chưa biết" (đang thăm dò) với "không có quyền": người có quyền Quản trị chỉ dùng
 *  một màn Quản trị, nên App chỉ chuyển hướng khi đã chắc chắn (không nháy các trang khác lúc đang thăm dò). */
export function useAdminAccessState(devUser: string): 'unknown' | 'yes' | 'no' {
  const probe = useApiResource((signal) => getAdminOverview({ devUser, signal }).then(() => true), [devUser]);
  if (probe.data === true) return 'yes';
  return probe.loading ? 'unknown' : 'no';
}

export function useTicketAccess(devUser: string): boolean {
  return useTicketAccessState(devUser) === 'yes';
}

/** Trang Tickets: "chưa biết" khi đang thăm dò, để App chỉ hiện trang "không có quyền" khi đã chắc (Spec 140 §2). */
export function useTicketAccessState(devUser: string): 'unknown' | 'yes' | 'no' {
  const probe = useApiResource((signal) => listTickets({ devUser, signal })
    .then((list) => list.can_create || list.can_manage).catch(() => false), [devUser], undefined, `tickets:access:${devUser}`);
  if (probe.data === true) return 'yes';
  return probe.data === false ? 'no' : 'unknown';
}

/** Số ticket từ `T-n` (target_ref của thông báo ticket); null khi không phải số ticket. */
export function ticketNumber(ref: string): number | null {
  const match = /^T-(\d+)$/i.exec(ref.trim());
  return match ? Number(match[1]) : null;
}
