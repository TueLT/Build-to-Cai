/**
 * Nút "⋯" trong thanh thao tác của câu trả lời (phản hồi vòng 2, mục H): chi tiết vận hành của lượt — thời lượng, số
 * bước model, token đã dùng, bản cấu hình agent — không còn nằm dưới câu trả lời. Số liệu lấy từ dòng hoạt động đã đọc
 * của cây run (dòng lượt đã đọc; chưa có thì đọc khi mở menu).
 */
import React from 'react';
import { maxOf, minOf } from '../../lib/numbers';
import { useTranslation } from 'react-i18next';
import { Ellipsis } from 'lucide';
import type { RunView } from '../../api/client';
import { useRunActivity } from '../../api/useRunActivity';
import { MorphIcon } from '../common/MorphIcon';
import { useSharedActivity } from './liveStatus';
import { formatTokens } from './RunTimeline';
import { formatMinutes } from './turnSummary';

export function RunDetailsMenu({ rootRun, viewer }: { rootRun: RunView; viewer: string }) {
  const { t } = useTranslation();
  const [open, setOpen] = React.useState(false);
  const ref = React.useRef<HTMLSpanElement>(null);
  const shared = useSharedActivity(`${viewer}:${rootRun.run_id}`);
  const fetched = useRunActivity(rootRun.run_id, viewer, false, open && !shared).view?.items;
  const items = shared ?? fetched ?? [];
  React.useEffect(() => {
    if (!open) return;
    const onPointer = (event: PointerEvent) => { if (!ref.current?.contains(event.target as Node)) setOpen(false); };
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') { event.preventDefault(); setOpen(false); } };
    document.addEventListener('pointerdown', onPointer);
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('pointerdown', onPointer); document.removeEventListener('keydown', onKey); };
  }, [open]);
  const lastStep = [...items].reverse().find((item) => item.kind === 'model_step' && item.tree_steps_used != null);
  const started = items.length ? minOf(items.map((item) => Date.parse(item.started_at))) : NaN;
  const ended = items.length ? maxOf(items.map((item) => Date.parse(item.finished_at ?? item.started_at))) : NaN;
  const rows: [string, string][] = [];
  if (Number.isFinite(ended - started)) rows.push([t('runDetails.duration'), formatMinutes(ended - started, t)]);
  if (lastStep?.tree_steps_used) rows.push([t('runDetails.steps'), String(lastStep.tree_steps_used)]);
  if (lastStep?.tree_tokens_used != null) rows.push([t('runDetails.tokens'), formatTokens(lastStep.tree_tokens_used)]);
  if (rootRun.agent_config_revision != null) {
    rows.push([t('runDetails.config'), t('runDetails.revision', { revision: rootRun.agent_config_revision })]);
  }
  return (
    <span ref={ref} className="relative inline-flex">
      <button type="button" className="msg-tool" aria-label={t('chat.more')} title={t('chat.more')} aria-expanded={open}
        onClick={() => setOpen(!open)}>
        <MorphIcon icon={Ellipsis} size={15} />
      </button>
      {open && (
        <div role="dialog" aria-label={t('runDetails.title')} data-testid="run-details"
          className="absolute left-0 top-full z-30 mt-1 w-56 rounded-lg border border-[var(--border)] bg-[var(--card)] p-2 text-[length:var(--chat-meta)] shadow-lg">
          <p className="mb-1 font-semibold text-[var(--foreground)]">{t('runDetails.title')}</p>
          {rows.length ? (
            <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
              {rows.map(([label, value]) => (
                <React.Fragment key={label}>
                  <dt className="text-[var(--muted-foreground)]">{label}</dt>
                  <dd className="text-right text-[var(--foreground)]">{value}</dd>
                </React.Fragment>
              ))}
            </dl>
          ) : <p className="text-[var(--muted-foreground)]">{t('runDetails.none')}</p>}
        </div>
      )}
    </span>
  );
}
