import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Image } from 'lucide';
import { asApiError, listComputerActions, type ApiError, type ComputerActionView } from '../../../api/client';
import { formatDateTime } from '../../../lib/locale';
import { visibleTimeout } from '../../../lib/pageVisibility';
import { ApiErrorBanner } from '../../common/ApiStateBanner';
import { Modal } from '../../common/Modal';
import { MorphIcon } from '../../common/MorphIcon';
import { ComputerScreenshot } from './ComputerScreenshot';
import { describeAction, hostOf, reasonLabel } from './computerLabels';

const POLL_MS = 3000;
/** Giữ ngần này dòng gần nhất trong panel; trace đầy đủ ở màn quản trị. */
const KEEP = 50;

const DECISION_TONE: Record<ComputerActionView['decision'], string> = {
  allowed: '', approved: 'green', pending: 'decide', denied: 'red', refused: 'red', failed: 'red', blocked: 'red',
};

/** Gộp trang mới vào danh sách theo `action_id` (dòng đã có được thay: quyết định đổi từ chờ duyệt sang đã duyệt…). */
export function mergeActions(current: ComputerActionView[], incoming: ComputerActionView[]): ComputerActionView[] {
  const byId = new Map(current.map((item) => [item.action_id, item]));
  for (const item of incoming) byId.set(item.action_id, item);
  return [...byId.values()].sort((a, b) => a.seq - b.seq).slice(-KEEP);
}

/**
 * Hoạt động của phiên (Spec 172 §7, PC-6): mỗi bước của agent, của người (tiếp quản, đăng nhập riêng) và của nền tảng,
 * mới nhất trên cùng, có lý do khi bị chặn hoặc chờ duyệt và ảnh chụp sau bước. Đọc tiếp theo `seq` khi phiên còn sống;
 * còn bước chờ duyệt thì đọc lại từ bước đó để thấy quyết định mới.
 */
export function ComputerTrace({ sessionId, devUser, live, viewport }: {
  sessionId: string;
  devUser: string;
  live: boolean;
  viewport: readonly number[];
}) {
  const { t } = useTranslation();
  const [items, setItems] = useState<ComputerActionView[]>([]);
  const [error, setError] = useState<ApiError | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [open, setOpen] = useState<ComputerActionView | null>(null);
  const lastSeq = useRef<number | undefined>(undefined);
  const itemsRef = useRef<ComputerActionView[]>([]);
  itemsRef.current = items;

  useEffect(() => {
    lastSeq.current = undefined;
    itemsRef.current = [];
    setItems([]);
    setLoaded(false);
  }, [sessionId, devUser]);

  useEffect(() => {
    let active = true;
    let cancel = () => {};
    const controller = new AbortController();
    const read = async () => {
      try {
        const waiting = itemsRef.current.find((item) => item.decision === 'pending');
        const afterSeq = waiting ? waiting.seq - 1 : lastSeq.current;
        const page = await listComputerActions(sessionId, { devUser, signal: controller.signal, afterSeq, limit: 200 });
        if (!active) return;
        if (page.items.length) {
          lastSeq.current = Math.max(lastSeq.current ?? 0, page.items[page.items.length - 1].seq);
          const merged = mergeActions(itemsRef.current, page.items);
          itemsRef.current = merged;
          setItems(merged);
        }
        setError(null);
        setLoaded(true);
      } catch (cause) {
        if (!active || controller.signal.aborted) return;
        setError(asApiError(cause));
        setLoaded(true);
      }
      if (active && live) cancel = visibleTimeout(() => void read(), POLL_MS);
    };
    void read();
    return () => {
      active = false;
      controller.abort();
      cancel();
    };
  }, [sessionId, devUser, live]);

  const rows = [...items].reverse();
  return (
    <section aria-label={t('computer.trace.title')} className="space-y-2">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">{t('computer.trace.title')}</h3>
      {error && <ApiErrorBanner error={error} />}
      {loaded && rows.length === 0 && !error && (
        <p className="text-xs text-[var(--muted-foreground)]">{t('computer.trace.empty')}</p>
      )}
      <ol className="divide-y divide-[var(--border)] rounded-[var(--radius-md)] border border-[var(--border)] empty:hidden"
        data-testid="computer-trace">
        {rows.map((item) => {
          const reason = item.decision === 'blocked' || item.decision === 'pending' || item.classification === 'consequential'
            || item.classification === 'handoff' ? reasonLabel(t, item.reason) : '';
          return (
            <li key={item.action_id} className="flex items-start gap-2 px-2.5 py-2 text-xs" data-testid="computer-trace-row"
              data-member={item.member} data-decision={item.decision}>
              <div className="min-w-0 flex-1 space-y-0.5">
                <p className="break-words font-medium text-[var(--foreground)]">
                  {item.actor === 'user' ? t('computer.trace.byYou') : item.actor === 'platform' ? t('computer.trace.byPlatform') : null}
                  {describeAction(t, item.member, item.args)}
                </p>
                <p className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[var(--muted-foreground)]">
                  <time dateTime={item.started_at}>{formatDateTime(item.started_at)}</time>
                  {item.url ? <span className="truncate" title={item.url}>· {hostOf(item.url)}</span> : null}
                  {item.decision !== 'allowed' && (
                    <span className={`badge ${DECISION_TONE[item.decision]}`}>{t(`computer.decision.${item.decision}`)}</span>
                  )}
                </p>
                {reason && <p className="text-[var(--muted-foreground)]">{reason}</p>}
              </div>
              {item.has_screenshot && (
                <button type="button" className="icon-button flex-none" onClick={() => setOpen(item)}
                  aria-label={t('computer.trace.screenshot', { step: describeAction(t, item.member, item.args) })}>
                  <MorphIcon icon={Image} size={14} />
                </button>
              )}
            </li>
          );
        })}
      </ol>
      <Modal isOpen={open !== null} onClose={() => setOpen(null)} size="full"
        title={open ? describeAction(t, open.member, open.args) : ''}
        description={open?.url ?? undefined}>
        {open && <ComputerScreenshot actionId={open.action_id} devUser={devUser} viewport={viewport}
          alt={t('computer.trace.screenshotAlt', { page: open.title || hostOf(open.url) })} />}
      </Modal>
    </section>
  );
}
