import { useEffect, useRef } from 'react';
import { getPushConfig } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { useApprovalMode } from '../../api/useApprovalMode';
import { useBrowserNotificationPermission } from '../../lib/browserNotifications';
import { usePresence } from '../../lib/presence';
import { enablePushOnThisDevice, pushDeclinedOnThisDevice, pushSupport, registerServiceWorker } from '../../lib/webPush';

export function usePushConfig(devUser: string) {
  return useApiResource((signal) => getPushConfig({ devUser, signal }), [devUser], undefined, `push-config:${devUser}`);
}

/**
 * Phần không vẽ gì của thông báo ngoài app (Spec 168):
 * - báo hiện diện của tab này (`lib/presence.ts`) để server biết khi nào cần push;
 * - đăng ký service worker và nghe nó: bấm một push khi tab cAI đang mở → mở đúng chỗ trong trang (`onOpenPath`);
 * - kênh trình duyệt đang bật và trình duyệt đã cho phép → giữ thiết bị này trong danh sách nhận push (đăng ký lại mỗi lần
 *   tải trang để server có khóa mới nhất), trừ khi người dùng đã gỡ thiết bị này trong Cài đặt.
 */
export function OutOfAppNotifications({ devUser, onOpenPath }: { devUser: string; onOpenPath: (path: string) => void }) {
  usePresence(devUser);
  const prefs = useApprovalMode().notifications;
  const permission = useBrowserNotificationPermission();
  const config = usePushConfig(devUser).data;
  const openRef = useRef(onOpenPath);
  openRef.current = onOpenPath;

  useEffect(() => {
    if (pushSupport() !== 'supported') return undefined;
    void registerServiceWorker();
    const onMessage = (event: MessageEvent) => {
      const data = event.data as { type?: unknown; path?: unknown } | null;
      if (data?.type === 'cai:open' && typeof data.path === 'string' && data.path.startsWith('/')
        && !data.path.startsWith('//')) openRef.current(data.path);
    };
    navigator.serviceWorker.addEventListener('message', onMessage);
    return () => navigator.serviceWorker.removeEventListener('message', onMessage);
  }, []);

  const wanted = Boolean(prefs?.channels.browser) && permission === 'granted' && Boolean(config?.enabled && config.public_key);
  const publicKey = config?.public_key ?? null;
  useEffect(() => {
    if (!wanted || !publicKey || pushSupport() !== 'supported' || pushDeclinedOnThisDevice(devUser)) return;
    // Không đăng ký được (dịch vụ push không tới được, trình duyệt từ chối) thì thôi: chuông và thông báo trong trang vẫn có.
    enablePushOnThisDevice(publicKey, { devUser }).catch(() => undefined);
  }, [wanted, publicKey, devUser]);

  return null;
}
