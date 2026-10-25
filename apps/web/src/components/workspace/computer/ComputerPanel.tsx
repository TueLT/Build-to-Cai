import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { Laptop, Maximize2, Minimize2, Monitor, Power, X } from 'lucide';
import {
  asApiError, endComputerSession, getComputerSession, type ComputerSessionView,
} from '../../../api/client';
import { useApiResource } from '../../../api/useApiResource';
import { ApiErrorBanner } from '../../common/ApiStateBanner';
import { LoadingRegion } from '../../common/Loading';
import { Modal } from '../../common/Modal';
import { MorphIcon } from '../../common/MorphIcon';
import { toastApiError, toastSuccess } from '../../common/Toaster';
import { useRefDisplay } from '../identityDisplay';
import { ComputerFixSteps } from './ComputerFixSteps';
import { ComputerLiveView } from './ComputerLiveView';
import { ComputerTrace } from './ComputerTrace';
import { useDeviceName } from './useDeviceName';

const SESSION_REFRESH_MS = 5000;
/** Phóng to: khung hình lớn nhất mà đầu khung, trạng thái và nút Tiếp quản / Trả quyền vẫn trong màn. */
const EXPANDED_SCREEN_MAX = 'calc(100dvh - 15rem)';

/**
 * Khung "Máy tính" cạnh hội thoại (Spec 171 §1): xem trực tiếp, tiếp quản, kết thúc phiên, các bước sửa khi máy không
 * phản hồi (ER-4) và hoạt động của phiên. Nút phóng to đưa khung ra toàn màn, trên cả thanh bên (điện thoại luôn toàn màn).
 */
export function ComputerPanel({ sessionId, devUser, onClose, pendingOpener }: {
  sessionId: string;
  devUser: string;
  onClose: () => void;
  /** Cách mở yêu cầu đang chờ người của agent này (thẻ duyệt trong hội thoại), nếu có. */
  pendingOpener?: (agentId: string) => (() => void) | undefined;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const [generation, setGeneration] = useState(0);
  const resource = useApiResource((signal) => getComputerSession(sessionId, { devUser, signal }),
    [sessionId, devUser, generation], SESSION_REFRESH_MS);
  const [session, setSession] = useState<ComputerSessionView | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [confirmEnd, setConfirmEnd] = useState(false);
  const [ending, setEnding] = useState(false);
  useEffect(() => {
    if (resource.data) setSession(resource.data);
  }, [resource.data]);
  useEffect(() => setSession(null), [sessionId]);

  // Phóng to: <main> là `isolate` nên z-index trong đó không vượt được thanh bên. Khung luôn vẽ vào một nút riêng, nút đó
  // chuyển giữa chỗ của khung và <body>: live view không dựng lại (websocket, khung hình đang vẽ giữ nguyên).
  const slot = useRef<HTMLDivElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  const [host] = useState(() => document.createElement('div'));
  const moved = useRef(false);
  useLayoutEffect(() => {
    host.className = expanded ? 'fixed inset-0 z-50 flex bg-[var(--card)]' : 'flex h-full min-h-0 w-full';
    (expanded ? document.body : slot.current)?.appendChild(host);
    // Chuyển nút làm mất focus của nút vừa bấm: trả focus lại cho nút phóng to/thu nhỏ.
    if (moved.current) toggle.current?.focus();
    moved.current = true;
    return () => host.remove();
  }, [expanded, host]);

  const current = session?.session_id === sessionId ? session : null;
  const agentName = current ? refDisplay(current.agent_id).label : '';
  const deviceName = useDeviceName(current?.device_id, devUser);
  const ended = current ? ['ending', 'ended', 'failed'].includes(current.status) : false;

  const end = async () => {
    setEnding(true);
    try {
      const receipt = await endComputerSession(sessionId, { devUser });
      if (receipt.session) setSession(receipt.session);
      setConfirmEnd(false);
      toastSuccess(t('computer.panel.endedToast'));
    } catch (cause) {
      toastApiError(asApiError(cause));
    } finally {
      setEnding(false);
    }
  };

  const panel = (
    <aside aria-label={t('computer.panel.region', { agent: agentName || t('computer.panel.agentFallback') })}
      className="flex h-full min-h-0 w-full flex-col" data-testid="computer-panel" data-expanded={expanded ? 'true' : 'false'}>
      <header className="flex flex-none items-center gap-2 border-b border-[var(--border)] px-4 py-2.5">
        <MorphIcon icon={Monitor} size={16} className="flex-none text-[var(--muted-foreground)]" />
        <h2 className="min-w-0 flex-1 truncate text-sm font-semibold">
          {agentName ? t('computer.panel.title', { agent: agentName }) : t('computer.panel.titleLoading')}
        </h2>
        <button ref={toggle} type="button" className="icon-button max-lg:!hidden" onClick={() => setExpanded(!expanded)}
          aria-pressed={expanded} aria-label={t(expanded ? 'computer.panel.collapse' : 'computer.panel.expand')}>
          <MorphIcon icon={expanded ? Minimize2 : Maximize2} size={16} />
        </button>
        <button type="button" className="icon-button" onClick={onClose} aria-label={t('common.close')}>
          <MorphIcon icon={X} size={16} />
        </button>
      </header>
      <div className={`min-h-0 flex-1 space-y-4 overflow-y-auto p-4 ${expanded ? 'mx-auto w-full max-w-6xl' : ''}`}>
        {!current && resource.loading && <LoadingRegion loading label={t('computer.panel.loading')} />}
        {!current && resource.error && (
          resource.error.kind === 'not_found'
            ? <p className="text-xs text-[var(--muted-foreground)]">{t('computer.panel.notFound')}</p>
            : <ApiErrorBanner error={resource.error} onRetry={resource.reload} />
        )}
        {current?.device_id && (
          <p className="flex items-center gap-1.5 text-xs text-[var(--muted-foreground)]" data-testid="computer-on-device">
            <MorphIcon icon={Laptop} size={12} className="flex-none" />
            {t('computer.panel.onDevice', { device: deviceName || t('computer.step.yourComputer') })}
          </p>
        )}
        {current && (
          <>
            <ComputerLiveView key={`${current.session_id}-${generation}`} session={current} devUser={devUser}
              screenMaxHeight={expanded ? EXPANDED_SCREEN_MAX : undefined}
              onSessionChange={setSession} onEnded={resource.reload} onOpenPending={pendingOpener?.(current.agent_id)}
              onUnreachable={(retry) => (
                <ComputerFixSteps session={current} devUser={devUser} onRetry={retry} compact
                  onReopen={() => setGeneration((value) => value + 1)} onSessionChange={setSession} />
              )}
              footer={(
                <button type="button" className="btn ghost text-xs" onClick={() => setConfirmEnd(true)}
                  data-testid="computer-end">
                  <MorphIcon icon={Power} size={14} /> {t('computer.panel.end')}
                </button>
              )} />
            {ended && (
              <p className="text-xs text-[var(--muted-foreground)]">{t('computer.panel.endedNote', { agent: agentName })}</p>
            )}
            {!ended && (
              <ComputerFixSteps session={current} devUser={devUser} collapsed
                onReopen={() => setGeneration((value) => value + 1)} onSessionChange={setSession} />
            )}
            <ComputerTrace sessionId={current.session_id} devUser={devUser} live={!ended} viewport={current.viewport} />
          </>
        )}
      </div>
      <Modal isOpen={confirmEnd} onClose={() => setConfirmEnd(false)} size="sm" title={t('computer.panel.endTitle')}
        footer={(
          <>
            <button type="button" className="btn ghost text-xs" onClick={() => setConfirmEnd(false)}>{t('computer.cancel')}</button>
            <button type="button" className="btn danger text-xs" disabled={ending} onClick={() => void end()}
              data-testid="computer-end-confirm">
              {t('computer.panel.end')}
            </button>
          </>
        )}>
        <p className="text-sm">{t('computer.panel.endBody', { agent: agentName })}</p>
      </Modal>
    </aside>
  );
  return <div ref={slot} className="contents">{createPortal(panel, host)}</div>;
}
