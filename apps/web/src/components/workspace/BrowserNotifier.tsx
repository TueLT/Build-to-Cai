import { useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { listNotifications, type NotificationView } from '../../api/client';
import { useApprovalMode } from '../../api/useApprovalMode';
import { useStreamUpdates } from '../../api/useWorkspaceStream';
import { showSystemNotice, useBrowserNotificationPermission, userIsAway } from '../../lib/browserNotifications';
import { previewText } from './displayText';
import { useHumanizeRefs } from './identityDisplay';
import { notificationKindKey } from './NotificationBell';

/** Gom các thông báo tới gần nhau rồi đọc một lần; quá nhiều thì hiện một thông báo gộp. */
const BATCH_MS = 800;
const MAX_SINGLE = 3;

/**
 * Thông báo hệ thống của trình duyệt (Spec 140 §5, D9): khi người dùng không ở trên tab cAI và stream báo thông báo
 * mới, đọc danh sách chưa đọc rồi hiện những thông báo thuộc nhóm đã bật cho kênh trình duyệt. Bấm vào thì mở đúng chỗ
 * như bấm trong chuông. Chỉ chạy khi kênh trình duyệt bật và trình duyệt này đã cho phép; không vẽ gì.
 */
export function BrowserNotifier({ devUser, onOpen }: { devUser: string; onOpen: (notification: NotificationView) => void }) {
  const { t } = useTranslation();
  const { subscribeNotifications } = useStreamUpdates();
  const prefs = useApprovalMode().notifications;
  const permission = useBrowserNotificationPermission();
  const humanize = useHumanizeRefs();
  const latest = useRef({ prefs, onOpen, humanize, t });
  latest.current = { prefs, onOpen, humanize, t };
  const enabled = permission === 'granted' && Boolean(prefs?.channels.browser);

  useEffect(() => {
    if (!enabled) return undefined;
    const pending = new Set<string>();
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;

    const flush = async () => {
      timer = undefined;
      const ids = new Set(pending);
      pending.clear();
      try {
        const page = await listNotifications({ devUser, unread: true, signal: controller.signal });
        const { prefs: current, onOpen: open, humanize: names, t: tr } = latest.current;
        const fresh = page.items.filter((item) => ids.has(item.notification_id)
          && !item.kind.startsWith('template_change.') && current?.categories[item.category]?.browser);
        if (fresh.length > MAX_SINGLE) {
          await showSystemNotice({ title: 'cAI', body: tr('notifications.browserMany', { count: fresh.length }),
            tag: 'cai-notifications', onClick: () => {} });
          return;
        }
        for (const item of fresh) {
          await showSystemNotice({ title: tr(notificationKindKey(item.kind)), body: previewText(names(item.summary)),
            tag: item.notification_id, url: `/notifications/${encodeURIComponent(item.notification_id)}`,
            onClick: () => open(item) });
        }
      } catch { /* Không đọc được thì thôi: chuông trong app vẫn có thông báo. */ }
    };

    const unsubscribe = subscribeNotifications((notificationId) => {
      if (!userIsAway()) return;
      pending.add(notificationId);
      timer ??= setTimeout(() => void flush(), BATCH_MS);
    });
    return () => { unsubscribe(); controller.abort(); clearTimeout(timer); };
  }, [enabled, devUser, subscribeNotifications]);

  return null;
}
