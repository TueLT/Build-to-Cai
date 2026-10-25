import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Hand, Keyboard, LoaderCircle, RotateCcw, Undo2 } from 'lucide';
import { asApiError, controlComputerSession, type ComputerSessionView } from '../../../api/client';
import { MorphIcon } from '../../common/MorphIcon';
import { toastApiError } from '../../common/Toaster';
import { useRefDisplay } from '../identityDisplay';
import { ComputerScreen, type ComputerScreenHandle } from './ComputerScreen';
import { useComputerLive } from './useComputerLive';
import { pageLabel } from './computerLabels';
import type { LiveStatus } from './liveInput';

/** Tông của chip trạng thái kết nối (class `.status` trong styles.css). */
const STATUS_TONE: Record<LiveStatus | 'starting', string> = {
  starting: 'progress',
  connecting: 'progress',
  live: 'done',
  reconnecting: 'waiting',
  unreachable: 'blocked',
  ended: '',
  blocked: 'blocked',
};

/**
 * Xem trực tiếp một phiên máy tính và tiếp quản (Spec 171 §2, PC-2, PC-8): chip trạng thái (đang khởi động / đang kết
 * nối / trực tiếp / đang nối lại / không kết nối được / đã kết thúc), ai đang điều khiển, trang đang mở, khung hình, và
 * nút **Tiếp quản** / **Trả quyền**. Xem không trao quyền; chỉ chủ phiên tiếp quản được (server kiểm).
 */
export function ComputerLiveView({ session, devUser, onSessionChange, onEnded, footer, onUnreachable, onOpenPending,
  screenMaxHeight }: {
  session: ComputerSessionView;
  devUser: string;
  onSessionChange: (session: ComputerSessionView) => void;
  /** Server báo phiên đã kết thúc (đóng 4404) trước khi `session` kịp đổi: nơi giữ phiên đọc lại. */
  onEnded?: () => void;
  /** Nút thêm ở hàng điều khiển (vd. "Xong, tiếp tục" của thẻ giao bước). */
  footer?: React.ReactNode;
  /** Hiện các bước sửa (ER-4) khi live view không kết nối được. */
  onUnreachable?: (retry: () => void) => React.ReactNode;
  /** Mở yêu cầu đang chờ người (thẻ duyệt/đăng nhập): nhãn "Cần bạn" thành nút. Trên điện thoại khung máy tính che cả hội
   * thoại nên đây là đường tới yêu cầu mà không phải đóng khung. */
  onOpenPending?: () => void;
  /** Chiều cao tối đa của khung hình (CSS): khung hình, trạng thái và nút Tiếp quản / Trả quyền cùng nằm trong màn. */
  screenMaxHeight?: string;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const screen = useRef<ComputerScreenHandle>(null);
  const onFrame = useCallback((frame: Blob) => screen.current?.drawFrame(frame), []);
  const sessionEnded = session.status === 'ended' || session.status === 'failed';
  const live = useComputerLive({ sessionId: session.session_id, devUser, enabled: !sessionEnded, onFrame });
  const [busy, setBusy] = useState<'take' | 'return' | null>(null);
  const [announcement, setAnnouncement] = useState('');
  // Kết quả của Tiếp quản/Trả quyền hiện ngay, tới khi tin trạng thái kế của live view (≤ 1 giây) xác nhận.
  const [requested, setRequested] = useState<ComputerSessionView['controller'] | null>(null);
  useEffect(() => setRequested(null), [live.state.controller]);
  const onEndedRef = useRef(onEnded);
  onEndedRef.current = onEnded;
  useEffect(() => {
    if (live.status === 'ended' && !sessionEnded) onEndedRef.current?.();
  }, [live.status, sessionEnded]);

  const controller = requested ?? live.state.controller ?? session.controller;
  const status: LiveStatus | 'starting' = sessionEnded ? 'ended'
    : live.status === 'live' && (live.state.session ?? session.status) === 'starting' ? 'starting' : live.status;
  const ended = status === 'ended';
  const inControl = controller === 'user' && !ended && live.status === 'live';
  const agentName = refDisplay(session.agent_id).label;
  const url = live.state.url ?? session.url ?? '';
  const title = live.state.title ?? session.title ?? '';
  const page = pageLabel(url, title);
  // "Cần bạn": agent đang chờ người. Phiên cũng được giữ khi bạn đang điều khiển; lúc đó chỉ báo khi có yêu cầu thật đang
  // chờ (nút mở yêu cầu), không nhắc bạn làm việc bạn đang làm.
  const needsYou = (live.state.waitingForUser || session.waiting_for_user) && !ended
    && (controller !== 'user' || onOpenPending !== undefined);

  // Đổi người điều khiển → thông báo cho trình đọc màn hình (Spec 171 §7).
  const previous = useRef(controller);
  useEffect(() => {
    if (previous.current === controller) return;
    previous.current = controller;
    if (controller === 'user') setAnnouncement(t('computer.live.announce.user'));
    else if (controller === 'agent') setAnnouncement(t('computer.live.announce.agent', { agent: agentName }));
  }, [controller, agentName, t]);

  const control = async (action: 'take' | 'return') => {
    setBusy(action);
    try {
      const next = await controlComputerSession(session.session_id, action, { devUser });
      setRequested(next.controller);
      onSessionChange(next);
      if (action === 'take') requestAnimationFrame(() => screen.current?.focusKeyboard());
    } catch (cause) {
      toastApiError(asApiError(cause));
    } finally {
      setBusy(null);
    }
  };

  const overlay = !ended && (live.status !== 'live' || !live.hasFrame) ? (
    <div role="status" className="absolute inset-0 flex flex-col items-center justify-center gap-2 overflow-y-auto bg-[var(--secondary)] p-4 text-center text-xs text-[var(--muted-foreground)]">
      {live.status === 'unreachable' || live.status === 'blocked' ? (
        <>
          <p className="font-medium text-[var(--foreground)]">
            {t(live.status === 'blocked' ? 'computer.live.blocked'
              : live.reason === 'too_many_viewers' ? 'computer.live.tooManyViewers' : 'computer.live.unreachable')}
          </p>
          {live.status === 'unreachable' && (onUnreachable?.(live.retry) ?? (
            <button type="button" className="btn ghost text-xs" onClick={live.retry}>
              <MorphIcon icon={RotateCcw} size={14} /> {t('computer.fix.retry.label')}
            </button>
          ))}
        </>
      ) : (
        <>
          <MorphIcon icon={LoaderCircle} size={18} className="animate-spin" />
          <span>{t(status === 'starting' ? 'computer.status.starting'
            : live.status === 'reconnecting' ? 'computer.status.reconnecting' : 'computer.status.connecting')}</span>
        </>
      )}
    </div>
  ) : ended ? (
    <div role="status" className="absolute inset-0 flex items-center justify-center bg-[var(--secondary)]/90 p-4 text-center text-xs text-[var(--muted-foreground)]">
      {t('computer.live.ended')}
    </div>
  ) : null;

  return (
    <section aria-label={t('computer.live.region', { agent: agentName })} className="space-y-2" data-testid="computer-live"
      data-status={status} data-controller={controller ?? ''}>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
        <span className={`status ${STATUS_TONE[status]}`} data-testid="computer-status">
          <span className="dot" />
          <span>{t(`computer.status.${status}`)}</span>
        </span>
        {!ended && controller && (
          <span className={`badge ${controller === 'user' ? 'decide' : 'info'}`} data-testid="computer-controller">
            {controller === 'user' ? t('computer.live.youControl') : t('computer.live.agentControls', { agent: agentName })}
          </span>
        )}
        {needsYou && (onOpenPending ? (
          <button type="button" className="badge amber cursor-pointer underline-offset-2 hover:underline focus-visible:outline focus-visible:outline-2"
            onClick={onOpenPending} aria-label={t('computer.live.openPending')} data-testid="computer-open-pending">
            {t('computer.live.needsYou')}
          </button>
        ) : <span className="badge amber">{t('computer.live.needsYou')}</span>)}
      </div>
      {url && (
        <p className="truncate text-xs text-[var(--muted-foreground)]" title={url} data-testid="computer-url">
          {title ? <span className="font-medium text-[var(--foreground)]">{title}</span> : null}
          {title ? ' · ' : null}<span className="mono">{url}</span>
        </p>
      )}

      <ComputerScreen ref={screen} viewport={session.viewport} inControl={inControl} send={live.send} maxHeight={screenMaxHeight}
        label={page ? t('computer.live.screenAlt', { agent: agentName, page }) : t('computer.live.screenAltBlank', { agent: agentName })}
        onKeyboardRelease={() => setAnnouncement(t('computer.live.keyboardReleased'))}>
        {overlay}
      </ComputerScreen>

      {live.rejectedInput && controller !== 'user' && (
        <p role="status" className="text-xs text-[var(--amber)]">{t('computer.live.notInControl')}</p>
      )}
      {!ended && (
        <div className="flex flex-wrap items-center gap-2">
          {controller === 'user' ? (
            <button type="button" className="btn primary text-xs" disabled={busy !== null} onClick={() => void control('return')}
              data-testid="computer-return">
              <MorphIcon icon={Undo2} size={14} /> {t('computer.live.return')}
            </button>
          ) : (
            <button type="button" className="btn primary text-xs" disabled={busy !== null || live.status !== 'live'}
              onClick={() => void control('take')} data-testid="computer-take">
              <MorphIcon icon={Hand} size={14} /> {t('computer.live.take')}
            </button>
          )}
          {inControl && (
            <button type="button" className="btn ghost text-xs" onClick={() => screen.current?.focusKeyboard()}
              data-testid="computer-keyboard-button">
              <MorphIcon icon={Keyboard} size={14} /> {t('computer.live.typeHere')}
            </button>
          )}
          {footer}
        </div>
      )}
      {/* Dưới hàng nút: hiện khi tiếp quản mà không đẩy nút Trả quyền xuống (điện thoại: xuống dưới chân của phiếu duyệt). */}
      {inControl && <p className="text-xs text-[var(--muted-foreground)]">{t('computer.live.controlHint')}</p>}
      <p aria-live="polite" className="sr-only">{announcement}</p>
    </section>
  );
}
