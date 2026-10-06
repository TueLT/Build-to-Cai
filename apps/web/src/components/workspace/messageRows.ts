/**
 * Hàng tin kiểu Slack (wireframe phòng đã duyệt 04/10): mọi mục của luồng chính căn trái theo người nói — avatar · tên ·
 * giờ ở đầu hàng, nội dung bên dưới. Các mục liền nhau của cùng một người trong vòng 5 phút gộp dưới một đầu hàng (mục
 * sau chỉ hiện giờ ở lề trái khi rê chuột). Đổi ngày chèn vạch "Hôm nay · 29/09" — trừ vạch đầu tiên khi hội thoại bắt
 * đầu hôm nay (user yêu cầu 06/10: chat trong ngày không cần vạch; sang ngày sau mới hiện). Vạch "Tin mới" đứng trước mục
 * chưa đọc đầu tiên của người khác.
 *
 * Thuần, không phụ thuộc React: `ConversationView` dựng danh sách mục (tin, dòng lượt, thẻ việc, tin đang gửi…) rồi gom.
 */

/** Một mục của luồng chính. `author` rỗng: mục hệ thống (lỗi của yêu cầu…) đứng riêng, không đầu hàng. `time` rỗng:
 * theo giờ của nhóm đang mở. `sequence`: thứ tự tin trong history (để biết đã đọc chưa). */
export interface RowItem<T> {
  key: string;
  author: string | null;
  time: string | null;
  sequence?: number;
  value: T;
}

export type StreamRow<T> =
  | { kind: 'day'; key: string; time: string }
  | { kind: 'unread'; key: string }
  | { kind: 'group'; key: string; author: string | null; time: string | null; items: RowItem<T>[] };

/** Cùng người trong khoảng này thì gộp dưới một đầu hàng (như Slack). */
export const GROUP_WINDOW_MS = 5 * 60_000;

function parse(time: string | null | undefined): number {
  const value = time ? Date.parse(time) : NaN;
  return Number.isNaN(value) ? NaN : value;
}

/** Ngày theo giờ máy (`yyyy-mm-dd`) để so đổi ngày. */
export function localDay(time: string): string {
  const date = new Date(time);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
}

/**
 * Gom mục thành hàng. `unreadAfter`: sequence đã đọc tới (tin của người khác có sequence lớn hơn là "Tin mới"); không có
 * thì không chèn vạch. `viewer`: tin của chính mình không tính là chưa đọc. `today` (`localDay` của bây giờ): vạch ngày
 * đầu tiên rơi vào hôm nay thì bỏ.
 */
export function groupRows<T>(items: RowItem<T>[], { unreadAfter, viewer, today, windowMs = GROUP_WINDOW_MS }: {
  unreadAfter?: number | null;
  viewer?: string;
  today?: string;
  windowMs?: number;
} = {}): StreamRow<T>[] {
  const rows: StreamRow<T>[] = [];
  let group: Extract<StreamRow<T>, { kind: 'group' }> | null = null;
  let groupLast = NaN;
  let day: string | null = null;
  let unreadPlaced = unreadAfter == null;
  for (const item of items) {
    const at = parse(item.time);
    if (!Number.isNaN(at)) {
      const itemDay = localDay(item.time!);
      if (itemDay !== day) {
        if (day !== null || itemDay !== today) rows.push({ kind: 'day', key: `day-${itemDay}-${item.key}`, time: item.time! });
        day = itemDay;
        group = null;
      }
    }
    if (!unreadPlaced && item.sequence != null && item.sequence > unreadAfter! && item.author && item.author !== viewer) {
      rows.push({ kind: 'unread', key: `unread-${item.key}` });
      unreadPlaced = true;
      group = null;
    }
    const joins = !!group && !!item.author && group.author === item.author
      && (Number.isNaN(at) || Number.isNaN(groupLast) || at - groupLast <= windowMs);
    if (joins) {
      group!.items.push(item);
    } else {
      group = { kind: 'group', key: `group-${item.key}`, author: item.author, time: item.time, items: [item] };
      rows.push(group);
      groupLast = NaN;
    }
    if (!Number.isNaN(at)) {
      groupLast = at;
      if (!group!.time) group!.time = item.time;
    }
    // Mục hệ thống không nhận mục sau vào nhóm của nó.
    if (!item.author) group = null;
  }
  return rows;
}
