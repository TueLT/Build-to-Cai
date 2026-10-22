/**
 * Cửa sổ đăng nhập của thẻ "Kết nối" trong hội thoại (Spec 137, north star AP-4): luồng OAuth mở ở cửa sổ con để
 * người dùng không rời hội thoại. Server của connector đưa cửa sổ con về trang Kết nối kèm `?connector=…&oauth=…`; trang
 * đó (chạy trong cửa sổ con) chuyển kết quả cho cửa sổ mở nó rồi tự đóng. Trình duyệt chặn cửa sổ con → đi thẳng trong
 * tab hiện tại như nút Kết nối ở trang Kết nối.
 */

export const CONNECT_WINDOW = 'cai-connect';
export const OAUTH_RETURN_MESSAGE = 'cai:oauth-return';

export interface OAuthReturnMessage {
  type: typeof OAUTH_RETURN_MESSAGE;
  connector: string;
  /** `connected` | `denied` | `error` (đăng nhập); `picked` (trang chọn file, Spec 131 §5). */
  result: string;
  reason: string | null;
  /** Chỉ với `picked`: số mục đã thêm, số mục bỏ qua, tài khoản đã chọn file. */
  count?: number;
  skipped?: number;
  account?: string | null;
}

export type OAuthReturn = Omit<OAuthReturnMessage, 'type'>;

/** Mở cửa sổ đăng nhập; null khi trình duyệt chặn cửa sổ con. Trang chọn file (Google Picker) cần cửa sổ rộng hơn. */
export function openConnectWindow(url: string, size: { width: number; height: number } = { width: 520, height: 720 }):
  Window | null {
  try {
    return window.open(url, CONNECT_WINDOW, `popup,width=${size.width},height=${size.height}`);
  } catch {
    return null;
  }
}

/** Trang Kết nối đang chạy trong cửa sổ đăng nhập của thẻ: gửi kết quả cho cửa sổ mở nó (cùng origin) rồi đóng. */
export function relayOAuthReturn(returned: OAuthReturn): boolean {
  try {
    if (window.name !== CONNECT_WINDOW || !window.opener || window.opener === window) return false;
    const message: OAuthReturnMessage = { type: OAUTH_RETURN_MESSAGE, ...returned };
    (window.opener as Window).postMessage(message, window.location.origin);
    window.close();
    return true;
  } catch {
    return false;
  }
}

export function isOAuthReturnMessage(event: MessageEvent): event is MessageEvent<OAuthReturnMessage> {
  const data = event.data as Partial<OAuthReturnMessage> | null;
  return event.origin === window.location.origin && !!data && data.type === OAUTH_RETURN_MESSAGE
    && typeof data.connector === 'string' && typeof data.result === 'string';
}
