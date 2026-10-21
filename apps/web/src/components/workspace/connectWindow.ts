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
  result: string;
  reason: string | null;
}

/** Mở cửa sổ đăng nhập; null khi trình duyệt chặn cửa sổ con. */
export function openConnectWindow(url: string): Window | null {
  try {
    return window.open(url, CONNECT_WINDOW, 'popup,width=520,height=720');
  } catch {
    return null;
  }
}

/** Trang Kết nối đang chạy trong cửa sổ đăng nhập của thẻ: gửi kết quả cho cửa sổ mở nó (cùng origin) rồi đóng. */
export function relayOAuthReturn(returned: { connector: string; result: string; reason: string | null }): boolean {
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
