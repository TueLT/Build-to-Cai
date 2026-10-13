import { useEffect, useMemo, useRef } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { getAdminRunTrace, type AdminRunTraceView, type AdminRunView } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { RUN_STATUS_TONE, STATUS_TONE_BADGE_CLASS } from './apiLabels';
import { AskAssistantButton } from './adminAssistant';
import { Detail, errorHintKey, formatMs, SpanFilters, SpanList, Stat, useSpanTree } from './traceParts';

function TraceBody({ trace, status }: { trace: AdminRunTraceView; status: AdminRunView['status'] }) {
  const { t, i18n } = useTranslation();
  // Backend luôn trả các trường này (có mặc định), schema sinh ra coi chúng là tùy chọn.
  const spans = useMemo(() => trace.spans ?? [], [trace.spans]);
  const totalMs = trace.total_ms ?? 0;
  const tree = useSpanTree(spans);

  if (trace.state === 'tracing_off') return <p className="text-sm text-[var(--muted-foreground)]">{t('admin.trace.tracingOff')}</p>;
  if (trace.state === 'not_found') return <p className="text-sm text-[var(--muted-foreground)]">{t('admin.trace.notFound')}</p>;

  return (
    <div className="space-y-3.5">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
        <Stat label={t('admin.trace.status.label')} value={<span className={`badge mono ${STATUS_TONE_BADGE_CLASS[RUN_STATUS_TONE[status]]}`}>{status}</span>} />
        <Stat label={t('admin.trace.totalTime')} value={formatMs(totalMs, i18n.language)} />
        <Stat label={t('admin.trace.tokens')} value={(trace.total_tokens ?? 0).toLocaleString(i18n.language)} />
        <Stat label={t('admin.trace.steps')} value={spans.length} />
        <Stat label={t('admin.trace.errors')} value={<span className={tree.errorCount ? 'text-[var(--red)]' : ''}>{tree.errorCount}</span>} />
      </div>
      {tree.slowest ? (
        <p className="text-xs text-[var(--muted-foreground)]">
          {t('admin.trace.slowest')}: <button type="button" className="mono underline decoration-dotted underline-offset-2 hover:text-[var(--foreground)]" onClick={() => tree.setSelectedId(tree.slowest!.span_id)}>{tree.slowest.name}</button> · {formatMs(tree.slowest.duration_ms, i18n.language)}
        </p>
      ) : null}
      <p className="rounded-lg bg-[var(--sidebar)] px-3 py-2 text-xs text-[var(--muted-foreground)]">{t('admin.trace.structureOnly')}</p>
      {trace.truncated && <p role="status" className="text-xs text-[var(--amber)]">{t('admin.trace.truncated')}</p>}
      <SpanFilters tree={tree} />
      <SpanList tree={tree} totalMs={totalMs} mode="timeline" locale={i18n.language} />
      {tree.selected ? <Detail span={tree.selected} spans={spans} total={totalMs} locale={i18n.language} /> : <p className="text-xs text-[var(--muted-foreground)]">{t('admin.trace.pickHint')}</p>}
    </div>
  );
}

/** Các bước của một lượt chạy (Spec 062), dạng ngăn bên phải như mock: backend đọc LangSmith, chỉ trả cấu trúc. */
export function AdminTraceDialog({ devUser, run, onClose }: { devUser: string; run: AdminRunView; onClose: () => void }) {
  const { t } = useTranslation();
  const trace = useApiResource((signal) => getAdminRunTrace(run.run_id, { devUser, signal }), [devUser, run.run_id]);
  const closeRef = useRef<HTMLButtonElement>(null);
  const traceUrl = run.trace_url ?? null;
  const unavailable = trace.data?.state === 'unavailable';

  // `onClose` đổi mỗi lần cha render; giữ trong ref để effect (focus, phím Esc) chỉ chạy một lần khi mở.
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    closeRef.current?.focus();
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') onCloseRef.current(); };
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('keydown', onKey); previous?.focus?.(); };
  }, []);

  return createPortal(
    <div className="fixed inset-0 z-50">
      <div className="absolute inset-0 bg-[var(--backdrop)]" onClick={onClose} aria-hidden="true" />
      <aside role="dialog" aria-modal="true" aria-label={t('admin.trace.title', { id: run.run_id })}
        className="absolute inset-y-0 right-0 flex w-[min(780px,100vw)] flex-col border-l border-[var(--border)] bg-[var(--background)] text-[var(--foreground)] shadow-[var(--shadow-dialog)]">
        <header className="flex items-center gap-2.5 border-b border-[var(--border)] px-4 py-3.5">
          <div className="min-w-0 flex-1">
            <h2 className="text-[15px] font-semibold">{t('admin.trace.heading')} · <span className="mono break-all">{run.run_id}</span></h2>
            <p className="text-xs text-[var(--muted-foreground)]">{run.agent_id} · {run.initiator_id}</p>
          </div>
          <AskAssistantButton label="assistant.askRun" prompt={t('assistant.promptRun', { run: run.run_id })} />
          {traceUrl ? (
            <a href={traceUrl} target="_blank" rel="noopener noreferrer" className="btn ghost">{t('admin.trace.openExternal')}<span aria-hidden="true"> ↗</span></a>
          ) : (
            <button type="button" className="btn ghost" disabled title={t('admin.trace.noExternalLinkTitle')}>{t('admin.trace.openExternal')}<span aria-hidden="true"> ↗</span></button>
          )}
          <button ref={closeRef} type="button" className="btn ghost" onClick={onClose} aria-label={t('common.close')}><span aria-hidden="true">✕</span></button>
        </header>
        <div className="flex flex-col gap-3.5 overflow-y-auto p-4">
          {trace.error ? <ApiErrorBanner error={trace.error} onRetry={trace.reload} /> : null}
          {!trace.error && (trace.loading || !trace.data) ? <ApiLoading label={t('admin.trace.loading')} /> : null}
          {unavailable ? (
            <div role="alert" className="space-y-2 text-sm">
              <div className="flex flex-wrap items-center gap-3">
                <span>{t('admin.trace.unavailable')}</span>
                <button type="button" className="btn ghost" onClick={trace.reload}>{t('common.retry')}</button>
              </div>
              {trace.data?.error_type ? (
                <p className="text-xs text-[var(--muted-foreground)]">
                  <span className="mono">{trace.data.error_type}</span> · {t(`admin.trace.errorHint.${errorHintKey(trace.data.error_type)}`)}
                </p>
              ) : null}
            </div>
          ) : null}
          {!trace.error && !unavailable && trace.data ? <TraceBody trace={trace.data} status={run.status} /> : null}
          {traceUrl ? null : <p className="text-xs text-[var(--muted-foreground)]">{t('admin.trace.noExternalLink')}</p>}
        </div>
      </aside>
    </div>,
    document.body,
  );
}
