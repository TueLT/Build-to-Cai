import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { LogOut, Monitor, Smartphone } from 'lucide';
import {
  asApiError, listMySessions, revokeMyOtherSessions, revokeMySession, type ApiError, type SessionView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { formatDateTime, formatRelativeTime, uiLocale } from '../../lib/locale';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion } from '../common/Loading';
import { Modal } from '../common/Modal';
import { MorphIcon } from '../common/MorphIcon';
import { toastApiError, toastSuccess } from '../common/Toaster';
import { sectionClass, sectionHeadingClass } from '../workspace/AgentFormParts';
import { useAccount } from './accountContext';

/** Trình duyệt và hệ điều hành đọc từ User-Agent (đủ để người dùng nhận ra thiết bị; không dùng cho quyết định nào). */
export function describeDevice(userAgent: string | null | undefined): { browser: string | null; os: string | null; mobile: boolean } {
  const ua = userAgent ?? '';
  const browser = /Edg\//.test(ua) ? 'Edge' : /OPR\//.test(ua) ? 'Opera' : /Firefox\//.test(ua) ? 'Firefox'
    : /Chrome\//.test(ua) ? 'Chrome' : /Safari\//.test(ua) && /Version\//.test(ua) ? 'Safari' : null;
  const os = /iPhone|iPad|iPod/.test(ua) ? 'iOS' : /Android/.test(ua) ? 'Android' : /Windows NT/.test(ua) ? 'Windows'
    : /CrOS/.test(ua) ? 'ChromeOS' : /Mac OS X|Macintosh/.test(ua) ? 'macOS' : /Linux/.test(ua) ? 'Linux' : null;
  return { browser, os, mobile: /Mobi|iPhone|Android/.test(ua) };
}

/** Thời lượng "24 giờ", "3 days"… theo ngôn ngữ giao diện, chọn đơn vị lớn nhất chia hết. */
export function formatDuration(seconds: number, language?: string): string {
  const [unit, size] = seconds % 86400 === 0 ? ['day', 86400] as const
    : seconds % 3600 === 0 ? ['hour', 3600] as const : ['minute', 60] as const;
  return new Intl.NumberFormat(uiLocale(language), { style: 'unit', unit, unitDisplay: 'long' })
    .format(Math.round(seconds / size));
}

type Pending = { kind: 'one'; session: SessionView } | { kind: 'others'; count: number } | null;

/**
 * Mục "Phiên đăng nhập" (Spec 112 §4, hàng north-star ST-5): các phiên Google còn hiệu lực của chính mình, thiết bị,
 * lần dùng cuối, IP rút gọn; đăng xuất một phiên hoặc mọi thiết bị khác (hỏi lại trước). Đăng xuất phiên hiện tại thì
 * về màn đăng nhập. Registry chỉ hiện mục này khi đăng nhập bằng Google.
 */
export function SessionsSettings() {
  const { t, i18n } = useTranslation();
  const account = useAccount();
  const devUser = account?.devUser ?? '';
  const sessions = useApiResource((signal) => listMySessions({ devUser, signal }), [devUser], undefined,
    `sessions:${devUser}`);
  const [pending, setPending] = useState<Pending>(null);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<ApiError | null>(null);

  // Thiết bị này luôn đứng đầu; các phiên khác theo lần dùng gần nhất (thứ tự của server).
  const items = [...(sessions.data?.items ?? [])].sort((a, b) => Number(b.current) - Number(a.current));
  const others = items.filter((item) => !item.current).length;
  // Hộp xác nhận giữ nội dung lúc mở trong khi đóng dần (danh sách đã tải lại thì số thiết bị khác đã đổi).
  const shownRef = useRef<Pending>(null);
  if (pending) shownRef.current = pending;
  const shown = pending ?? shownRef.current;

  const confirm = async () => {
    if (!pending || busy) return;
    setBusy(true); setFailure(null);
    try {
      if (pending.kind === 'one') {
        await revokeMySession(pending.session.session_id, { devUser });
        if (pending.session.current) {
          account?.onLogout();
          return;
        }
        toastSuccess(t('settings.sessions.revoked'));
      } else {
        const receipt = await revokeMyOtherSessions({ devUser });
        toastSuccess(t('settings.sessions.revokedOthers', { count: receipt.revoked }));
      }
      setPending(null);
      sessions.reload();
    } catch (cause) {
      const error = asApiError(cause);
      // Phiên vừa hết hạn hoặc bị đăng xuất ở nơi khác: đọc lại danh sách thay vì báo lỗi khó hiểu.
      if (error.code === 'session_not_found') { setPending(null); sessions.reload(); }
      else if (error.kind === 'forbidden') setFailure(error);
      else toastApiError(error);
    } finally {
      setBusy(false);
    }
  };

  const title = shown?.kind === 'one'
    ? (shown.session.current ? t('settings.sessions.confirmCurrentTitle') : t('settings.sessions.confirmOneTitle'))
    : t('settings.sessions.confirmOthersTitle');
  const body = shown?.kind === 'one'
    ? (shown.session.current ? t('settings.sessions.confirmCurrentBody') : t('settings.sessions.confirmOneBody'))
    : t('settings.sessions.confirmOthersBody', { count: shown?.count ?? others });

  return (
    <div className="max-w-2xl space-y-8">
      <section className={sectionClass} aria-label={t('settings.sessions.title')}>
        <h3 className={sectionHeadingClass}>{t('settings.sessions.title')}</h3>
        <p className="text-xs text-[var(--muted-foreground)]">
          {t('settings.sessions.intro', { idle: formatDuration(sessions.data?.idle_timeout_seconds ?? 86400, i18n.language) })}
        </p>
        {failure && <ApiErrorBanner error={failure} />}
        {sessions.error && !sessions.data ? <ApiErrorBanner error={sessions.error} onRetry={sessions.reload} />
          : sessions.loading && !sessions.data ? <LoadingRegion loading label={t('settings.sessions.loading')} />
          : items.length === 0 ? <p className="text-sm text-[var(--muted-foreground)]">{t('settings.sessions.empty')}</p>
          : (
            <ul className="divide-y divide-[var(--border)] rounded-lg border border-[var(--border)]"
              aria-label={t('settings.sessions.listLabel')}>
              {items.map((session) => {
                const device = describeDevice(session.user_agent);
                const name = device.browser && device.os
                  ? t('settings.sessions.deviceName', { browser: device.browser, os: device.os })
                  : device.browser ?? device.os ?? t('settings.sessions.unknownDevice');
                return (
                  <li key={session.session_id} className="flex items-start gap-3 px-4 py-3"
                    aria-label={session.current ? `${name} (${t('settings.sessions.thisDevice')})` : name}>
                    <span className="mt-0.5 flex-none text-[var(--muted-foreground)]">
                      <MorphIcon icon={device.mobile ? Smartphone : Monitor} size={18} />
                    </span>
                    <div className="min-w-0 flex-1 space-y-0.5">
                      <p className="flex flex-wrap items-center gap-2 text-sm font-medium">
                        <span className="truncate">{name}</span>
                        {session.current && (
                          <span className="rounded-full bg-[var(--secondary)] px-2 py-0.5 text-xs font-medium">
                            {t('settings.sessions.thisDevice')}
                          </span>
                        )}
                      </p>
                      <p className="text-xs text-[var(--muted-foreground)]">
                        <span title={formatDateTime(session.last_seen_at, i18n.language)}>
                          {session.current ? t('settings.sessions.activeNow')
                            : t('settings.sessions.lastActive', { when: formatRelativeTime(session.last_seen_at, i18n.language) })}
                        </span>
                        {session.ip_hint && <> · {t('settings.sessions.network', { network: session.ip_hint })}</>}
                      </p>
                      <p className="text-xs text-[var(--muted-foreground)]">
                        {t('settings.sessions.signedIn', { when: formatDateTime(session.created_at, i18n.language) })}
                      </p>
                    </div>
                    <button type="button" className="btn ghost !h-8 flex-none text-xs"
                      aria-label={t('settings.sessions.revokeLabel', { device: name })}
                      onClick={() => setPending({ kind: 'one', session })}>
                      {t('settings.sessions.revoke')}
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        {others > 0 && (
          <button type="button" className="btn inline-flex items-center gap-2" onClick={() => setPending({ kind: 'others', count: others })}>
            <MorphIcon icon={LogOut} size={16} />
            {t('settings.sessions.revokeOthers')}
          </button>
        )}
      </section>
      <Modal isOpen={pending !== null} onClose={() => !busy && setPending(null)} size="sm" title={title}
        footer={<>
          <button type="button" className="btn ghost" disabled={busy} onClick={() => setPending(null)}>
            {t('settings.sessions.cancel')}
          </button>
          <button type="button" className="btn danger" disabled={busy} onClick={() => void confirm()}>
            {busy ? t('settings.sessions.working') : t('settings.sessions.confirm')}
          </button>
        </>}>
        <p className="text-sm">{body}</p>
      </Modal>
    </div>
  );
}
