/**
 * Live view của máy tính agent (Spec 171 §2): đổi thao tác của người trên khung hình thành tin input gửi qua websocket,
 * và đổi mã đóng websocket thành việc client làm tiếp. Không phụ thuộc React để test thẳng.
 *
 * Tin input (server kiểm lại và kẹp toạ độ vào viewport):
 * - chuột: `{type:"mouse", action: move|down|up|wheel, x, y, button, clicks, dx, dy, ctrl, alt, shift, meta}`
 * - phím đặc biệt và tổ hợp: `{type:"key", action: down|up, key, code, ctrl, alt, shift, meta}`
 * - chữ (gồm chữ gõ bằng bộ gõ tiếng Việt): `{type:"text", text}` — sự kiện phím của trình duyệt không chèn chữ.
 */

export type MouseButton = 'left' | 'middle' | 'right';

export interface Modifiers {
  ctrl: boolean;
  alt: boolean;
  shift: boolean;
  meta: boolean;
}

export type MouseMessage = {
  type: 'mouse';
  action: 'move' | 'down' | 'up' | 'wheel';
  x: number;
  y: number;
  button: MouseButton;
  clicks: number;
  dx: number;
  dy: number;
} & Modifiers;

export type KeyMessage = { type: 'key'; action: 'down' | 'up'; key: string; code: string } & Modifiers;
export type TextMessage = { type: 'text'; text: string };
export type InputMessage = MouseMessage | KeyMessage | TextMessage;

/** Server nhận tối đa ngần này ký tự mỗi tin chữ (`computer.live.MAX_TEXT`); dài hơn thì cắt thành nhiều tin. */
export const MAX_TEXT_CHARS = 2000;

const BUTTONS: Record<number, MouseButton> = { 0: 'left', 1: 'middle', 2: 'right' };

export function mouseButton(button: number): MouseButton {
  return BUTTONS[button] ?? 'left';
}

export function modifiersOf(event: { ctrlKey: boolean; altKey: boolean; shiftKey: boolean; metaKey: boolean }): Modifiers {
  return { ctrl: event.ctrlKey, alt: event.altKey, shift: event.shiftKey, meta: event.metaKey };
}

/** Toạ độ con trỏ trong khung hình (px CSS) → toạ độ viewport của phiên. Khung hình giữ đúng tỉ lệ viewport. */
export function toViewport(clientX: number, clientY: number, rect: { left: number; top: number; width: number; height: number },
  viewport: readonly [number, number] | readonly number[]): { x: number; y: number } {
  const [width, height] = viewport;
  if (!rect.width || !rect.height) return { x: 0, y: 0 };
  const x = Math.round(((clientX - rect.left) / rect.width) * width);
  const y = Math.round(((clientY - rect.top) / rect.height) * height);
  return { x: Math.min(Math.max(x, 0), width - 1), y: Math.min(Math.max(y, 0), height - 1) };
}

export function mouseMessage(action: MouseMessage['action'], point: { x: number; y: number },
  extra: Partial<Pick<MouseMessage, 'button' | 'clicks' | 'dx' | 'dy'>> & Partial<Modifiers> = {}): MouseMessage {
  return {
    type: 'mouse', action, x: point.x, y: point.y, button: extra.button ?? 'left', clicks: extra.clicks ?? 1,
    dx: extra.dx ?? 0, dy: extra.dy ?? 0,
    ctrl: extra.ctrl ?? false, alt: extra.alt ?? false, shift: extra.shift ?? false, meta: extra.meta ?? false,
  };
}

/** Phím gửi bằng sự kiện phím; chữ in được không kèm Ctrl/Alt/Meta đi bằng tin chữ (qua sự kiện `input`). */
const SPECIAL_KEYS = new Set([
  'Enter', 'Tab', 'Backspace', 'Delete', 'Escape', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight',
  'Home', 'End', 'PageUp', 'PageDown', 'Insert',
  ...Array.from({ length: 12 }, (_, index) => `F${index + 1}`),
]);

/**
 * Sự kiện `keydown`/`keyup` → tin phím, hoặc `null` khi phím đó phải để ô nhập nhận (chữ in được, phím đang soạn của bộ
 * gõ, phím bổ trợ đứng một mình). Tổ hợp Ctrl/Meta/Alt + chữ (chọn hết, sao chép, hoàn tác…) đi bằng tin phím.
 */
export function keyMessage(action: 'down' | 'up', event: {
  key: string; code: string; ctrlKey: boolean; altKey: boolean; shiftKey: boolean; metaKey: boolean; isComposing?: boolean;
}): KeyMessage | null {
  if (event.isComposing || event.key === 'Process' || event.key === 'Unidentified' || event.key === 'Dead') return null;
  if (['Shift', 'Control', 'Alt', 'Meta', 'AltGraph', 'CapsLock'].includes(event.key)) return null;
  const printable = [...event.key].length === 1;
  const chord = event.ctrlKey || event.metaKey || (event.altKey && !event.shiftKey);
  if (printable && !chord) return null;
  // Ctrl/Cmd+V: dán chữ từ máy của người (sự kiện paste của ô nhập → tin chữ), không dán clipboard của máy agent.
  if (printable && (event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === 'v') return null;
  if (!printable && !SPECIAL_KEYS.has(event.key)) return null;
  return { type: 'key', action, key: event.key, code: event.code, ...modifiersOf(event) };
}

/** Chữ dài (dán) tách thành các tin vừa giới hạn của server, không cắt giữa một ký tự. */
export function textMessages(text: string): TextMessage[] {
  const chars = [...text];
  const messages: TextMessage[] = [];
  for (let start = 0; start < chars.length; start += MAX_TEXT_CHARS) {
    messages.push({ type: 'text', text: chars.slice(start, start + MAX_TEXT_CHARS).join('') });
  }
  return messages;
}

/** Trạng thái kết nối live view hiện cho người dùng (PC-8). */
export type LiveStatus = 'connecting' | 'live' | 'reconnecting' | 'unreachable' | 'ended' | 'blocked';

/** Mã đóng của server (`api/computer.py`) → việc client làm tiếp. */
export type CloseOutcome = 'new_ticket' | 'ended' | 'blocked' | 'too_many_viewers' | 'reconnect' | 'closed';

export function closeOutcome(code: number): CloseOutcome {
  switch (code) {
    case 1000:
      return 'closed';
    case 4401:
      return 'new_ticket';
    case 4403:
      return 'blocked';
    case 4404:
      return 'ended';
    case 4429:
      return 'too_many_viewers';
    default:
      return 'reconnect';
  }
}

/** Chờ trước lần nối lại thứ `attempt` (bắt đầu từ 0); quá số lần thì là "không kết nối được" và chờ người bấm Thử lại. */
export const RECONNECT_DELAYS_MS = [500, 1000, 2000, 4000, 8000];

export function reconnectDelay(attempt: number): number | null {
  return attempt < RECONNECT_DELAYS_MS.length ? RECONNECT_DELAYS_MS[attempt] : null;
}

/** Websocket URL cùng origin với trang (qua proxy dev/nginx/CloudFront như mọi request `/api`). */
export function liveSocketUrl(path: string, ticket: string, location: { protocol: string; host: string }): string {
  const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${scheme}//${location.host}${path}?ticket=${encodeURIComponent(ticket)}`;
}
