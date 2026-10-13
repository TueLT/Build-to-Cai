import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { formatDateTime } from '../../lib/locale';
import { getAdminRunTrace, type AdminRunTraceView, type RunStatus } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { RUN_STATUS_TONE, STATUS_TONE_BADGE_CLASS } from './apiLabels';
import { AskAssistantButton } from './adminAssistant';
import { BAR_CLASS, Detail, errorHintKey, formatMs, SpanFilters, SpanList, Stat, useSpanTree } from './traceParts';

type Mode = 'tree' | 'timeline';

/** Phần đầu của một trace mà màn chi tiết cần (từ danh sách trace hoặc từ danh sách run). */
export interface TraceHead {
  run_id: string; agent_id: string; initiator_id?: string | null; created_at: string; status: RunStatus; trace_url?: string | null;
}

function Segmented({ mode, onChange }: { mode: Mode; onChange: (mode: Mode) => void }) {
  const { t } = useTranslation();
  return (
    <div role="group" aria-label={t('traceTab.view')} className="inline-flex rounded-lg border border-[var(--border)] p-0.5 text-xs">
      {(['tree', 'timeline'] as const).map((item) => (
        <button key={item} type="button" aria-pressed={mode === item} onClick={() => onChange(item)}
          className={`rounded-md px-3 py-1 ${mode === item ? 'bg-[var(--sidebar)] font-medium text-[var(--foreground)]' : 'text-[var(--muted-foreground)]'}`}>
          {t(`traceTab.mode.${item}`)}
        </button>
      ))}
    </div>
  );
}

function Explorer({ trace, run, locale }: { trace: AdminRunTraceView; run: TraceHead; locale: string }) {
  const { t } = useTranslation();
  const spans = useMemo(() => trace.spans ?? [], [trace.spans]);
  const totalMs = trace.total_ms ?? 0;
  const tree = useSpanTree(spans);
  const [mode, setMode] = useState<Mode>('tree');
  const selected = tree.selected;

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
        <Stat label={t('admin.trace.status.label')} value={<span className={`badge mono ${STATUS_TONE_BADGE_CLASS[RUN_STATUS_TONE[run.status]]}`}>{run.status}</span>} />
        <Stat label={t('traceTab.latency')} value={formatMs(totalMs, locale)} />
        <Stat label={t('admin.trace.tokens')} value={(trace.total_tokens ?? 0).toLocaleString(locale)} />
        <Stat label={t('admin.trace.steps')} value={spans.length} />
        <Stat label={t('admin.trace.errors')} value={<span className={tree.errorCount ? 'text-[var(--red)]' : ''}>{tree.errorCount}</span>} />
      </div>
      {trace.truncated && <p role="status" className="text-xs text-[var(--amber)]">{t('admin.trace.truncated')}</p>}
      <div className="grid gap-4 lg:grid-cols-[minmax(340px,5fr)_minmax(0,7fr)]">
        <section aria-label={t('traceTab.structure')} className="min-w-0 space-y-2.5 rounded-xl border border-[var(--border)] bg-[var(--background)] p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold">{t('traceTab.structure')}</h3>
            <Segmented mode={mode} onChange={setMode} />
          </div>
          <SpanFilters tree={tree} />
          <div className="max-h-[60vh] overflow-y-auto">
            <SpanList tree={tree} totalMs={totalMs} mode={mode} locale={locale} />
          </div>
        </section>
        <section aria-label={t('traceTab.preview')} className="min-w-0 space-y-3 rounded-xl border border-[var(--border)] bg-[var(--background)] p-3">
          <h3 className="text-sm font-semibold">{t('traceTab.preview')}</h3>
          {selected ? (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <span className="mono break-all text-sm">{selected.name}</span>
                <span className="rounded border border-[var(--border)] px-1 text-[10px] uppercase tracking-wide text-[var(--muted-foreground)]">{t(`admin.trace.kind.${selected.kind}`)}</span>
                <span className={`inline-block h-2 w-2 rounded-full ${BAR_CLASS[selected.status]}`} aria-hidden="true" />
                <span className="text-xs text-[var(--muted-foreground)]">{t(`admin.trace.status.${selected.status}`)}</span>
              </div>
              <div className="relative h-3 rounded bg-[var(--sidebar)]" aria-hidden="true">
                <div className={`absolute inset-y-0.5 rounded ${BAR_CLASS[selected.status]}`}
                  style={{ left: `${(selected.offset_ms / Math.max(totalMs, 1)) * 100}%`, width: `${Math.max((selected.duration_ms / Math.max(totalMs, 1)) * 100, 0.8)}%` }} />
              </div>
              <Detail span={selected} spans={spans} total={totalMs} locale={locale} />
              <p className="rounded-lg bg-[var(--sidebar)] px-3 py-2 text-xs text-[var(--muted-foreground)]">{t('traceTab.noContent')}</p>
            </>
          ) : (
            <p className="text-sm text-[var(--muted-foreground)]">{t('traceTab.pickHint')}</p>
          )}
        </section>
      </div>
    </div>
  );
}

/** Màn chi tiết một trace kiểu Langfuse (Spec 062): cây/dòng thời gian bên trái, chi tiết bước bên phải. Chỉ cấu trúc. */
export function TraceExplorer({ devUser, run, onBack }: { devUser: string; run: TraceHead; onBack: () => void }) {
  const { t, i18n } = useTranslation();
  const trace = useApiResource((signal) => getAdminRunTrace(run.run_id, { devUser, signal }), [devUser, run.run_id]);
  const data = trace.data;
  const traceUrl = run.trace_url ?? null;
  return (
    <div className="space-y-3">
      <header className="flex flex-wrap items-center gap-3">
        <button type="button" className="btn ghost" onClick={onBack}>← {t('traceTab.back')}</button>
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-base font-semibold">{run.agent_id}</h2>
          <p className="text-xs text-[var(--muted-foreground)]">
            <span className="mono break-all">{run.run_id}</span> · {formatDateTime(run.created_at)} · {run.initiator_id}
          </p>
        </div>
        <AskAssistantButton label="assistant.askRun" prompt={t('assistant.promptRun', { run: run.run_id })} />
        {traceUrl ? (
          <a href={traceUrl} target="_blank" rel="noopener noreferrer" className="btn ghost">{t('admin.trace.openExternal')}<span aria-hidden="true"> ↗</span></a>
        ) : (
          <button type="button" className="btn ghost" disabled title={t('admin.trace.noExternalLinkTitle')}>{t('admin.trace.openExternal')}<span aria-hidden="true"> ↗</span></button>
        )}
      </header>
      {trace.error ? <ApiErrorBanner error={trace.error} onRetry={trace.reload} /> : null}
      {!trace.error && (trace.loading || !data) ? <ApiLoading label={t('admin.trace.loading')} /> : null}
      {data?.state === 'unavailable' ? (
        <div role="alert" className="space-y-2 text-sm">
          <div className="flex flex-wrap items-center gap-3">
            <span>{t('admin.trace.unavailable')}</span>
            <button type="button" className="btn ghost" onClick={trace.reload}>{t('common.retry')}</button>
          </div>
          {data.error_type ? (
            <p className="text-xs text-[var(--muted-foreground)]"><span className="mono">{data.error_type}</span> · {t(`admin.trace.errorHint.${errorHintKey(data.error_type)}`)}</p>
          ) : null}
        </div>
      ) : null}
      {data?.state === 'tracing_off' ? <p className="text-sm text-[var(--muted-foreground)]">{t('admin.trace.tracingOff')}</p> : null}
      {data?.state === 'not_found' ? <p className="text-sm text-[var(--muted-foreground)]">{t('admin.trace.notFound')}</p> : null}
      {data?.state === 'ok' ? <Explorer trace={data} run={run} locale={i18n.language} /> : null}
    </div>
  );
}
