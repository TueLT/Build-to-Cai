import React, { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { AdminTraceSpanView } from '../../api/client';

/** Các phần dùng chung của ngăn trace (tab Lượt chạy) và tab Trace: chỉ cấu trúc, không có nội dung của span. */
export type Span = AdminTraceSpanView;
export const KINDS: Span['kind'][] = ['agent', 'model', 'tool', 'assignment', 'wait', 'step'];
export const TICKS = [0, 25, 50, 75, 100];
export const ROW_COLUMNS = 'grid-cols-[minmax(170px,300px)_minmax(0,1fr)_64px]';

/** Màu thanh theo trạng thái; class đầy đủ (không ghép chuỗi) để Tailwind quét được. */
export const BAR_CLASS: Record<Span['status'], string> = {
  ok: 'bg-[var(--green)]', error: 'bg-[var(--red)]', wait: 'bg-[var(--amber)]', running: 'bg-[var(--info)] opacity-70',
};
const DOT_CLASS: Record<Span['status'], string> = {
  ok: 'bg-[var(--green)]', error: 'bg-[var(--red)]', wait: 'bg-[var(--amber)]', running: 'bg-[var(--info)]',
};

/** Gợi ý theo loại lỗi của SDK LangSmith (backend chỉ trả tên loại, không trả nội dung lỗi). */
export function errorHintKey(type: string): 'auth' | 'notFound' | 'connection' | 'config' | 'other' {
  if (/Auth/.test(type)) return 'auth';
  if (/NotFound/.test(type)) return 'notFound';
  if (/Connection|Timeout|SSL/.test(type)) return 'connection';
  if (/User/.test(type)) return 'config';
  return 'other';
}

export function formatMs(ms: number, locale: string): string {
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toLocaleString(locale, { maximumFractionDigits: 1, minimumFractionDigits: 1 })} s`;
}

export function Stat({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="rounded-lg border border-[var(--border)] bg-[var(--sidebar)] px-3 py-2">
      <p className="text-xs text-[var(--muted-foreground)]">{label}</p>
      <div className="text-base font-semibold tabular-nums">{value}</div>
    </div>
  );
}

export function Chip({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" aria-pressed={active} onClick={onClick}
      className={`rounded-full border px-2.5 py-0.5 text-xs ${active ? 'border-transparent bg-[var(--selected)] text-[var(--background)]' : 'border-[var(--border)] text-[var(--muted-foreground)] hover:text-[var(--foreground)]'}`}>
      {children}
    </button>
  );
}

/** Trạng thái của cây: thu/mở nhánh, lọc theo loại và lỗi, bước đang chọn. */
export function useSpanTree(spans: Span[]) {
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [kinds, setKinds] = useState<Set<Span['kind']>>(new Set());
  const [errorsOnly, setErrorsOnly] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const byId = useMemo(() => new Map(spans.map((span) => [span.span_id, span])), [spans]);
  const childCount = useMemo(() => {
    const counts = new Map<string, number>();
    for (const span of spans) if (span.parent_span_id) counts.set(span.parent_span_id, (counts.get(span.parent_span_id) ?? 0) + 1);
    return counts;
  }, [spans]);
  const presentKinds = useMemo(() => KINDS.filter((kind) => spans.some((span) => span.kind === kind)), [spans]);
  const errorCount = useMemo(() => spans.filter((span) => span.status === 'error').length, [spans]);
  const slowest = useMemo(() => [...spans].filter((span) => span.depth > 0).sort((a, b) => b.duration_ms - a.duration_ms)[0], [spans]);
  const parents = useMemo(() => spans.filter((span) => (childCount.get(span.span_id) ?? 0) > 0).map((span) => span.span_id), [spans, childCount]);

  // Bộ lọc: giữ bước khớp và mọi bước cha của nó để cây vẫn đọc được.
  const matching = useMemo(() => {
    if (kinds.size === 0 && !errorsOnly) return null;
    const keep = new Set<string>();
    for (const span of spans) {
      if ((kinds.size && !kinds.has(span.kind)) || (errorsOnly && span.status !== 'error')) continue;
      let current: Span | undefined = span;
      while (current && !keep.has(current.span_id)) {
        keep.add(current.span_id);
        current = current.parent_span_id ? byId.get(current.parent_span_id) : undefined;
      }
    }
    return keep;
  }, [spans, kinds, errorsOnly, byId]);

  const visible = useMemo(() => {
    const rows: Span[] = [];
    let hideBelow: number | null = null;
    for (const span of spans) {
      if (hideBelow !== null) {
        if (span.depth > hideBelow) continue;
        hideBelow = null;
      }
      if (matching && !matching.has(span.span_id)) continue;
      rows.push(span);
      if (collapsed.has(span.span_id) && (childCount.get(span.span_id) ?? 0) > 0) hideBelow = span.depth;
    }
    return rows;
  }, [spans, matching, collapsed, childCount]);

  return {
    spans, byId, childCount, presentKinds, errorCount, slowest, visible, collapsed, kinds, errorsOnly, selectedId,
    selected: selectedId ? byId.get(selectedId) : undefined,
    setSelectedId, setErrorsOnly,
    toggleKind: (kind: Span['kind']) => setKinds((current) => { const next = new Set(current); if (next.has(kind)) next.delete(kind); else next.add(kind); return next; }),
    toggleCollapsed: (id: string) => setCollapsed((current) => { const next = new Set(current); if (next.has(id)) next.delete(id); else next.add(id); return next; }),
    collapseAll: () => setCollapsed(new Set(parents)),
    expandAll: () => setCollapsed(new Set()),
  };
}
export type SpanTree = ReturnType<typeof useSpanTree>;

/** Chip lọc theo loại, "Chỉ bước lỗi" và nút thu/mở hết. */
export function SpanFilters({ tree }: { tree: SpanTree }) {
  const { t } = useTranslation();
  return (
    <div className="flex flex-wrap items-center gap-1.5" role="toolbar" aria-label={t('admin.trace.filters')}>
      {tree.presentKinds.map((kind) => <Chip key={kind} active={tree.kinds.has(kind)} onClick={() => tree.toggleKind(kind)}>{t(`admin.trace.kind.${kind}`)}</Chip>)}
      <Chip active={tree.errorsOnly} onClick={() => tree.setErrorsOnly((value) => !value)}>{t('admin.trace.onlyErrors')}</Chip>
      <span className="ml-auto flex gap-2 text-xs">
        <button type="button" className="underline decoration-dotted underline-offset-2" onClick={tree.collapseAll}>{t('admin.trace.collapseAll')}</button>
        <button type="button" className="underline decoration-dotted underline-offset-2" onClick={tree.expandAll}>{t('admin.trace.expandAll')}</button>
      </span>
    </div>
  );
}

/** Danh sách các bước. `timeline` vẽ thanh thời gian (thác nước); `tree` chỉ hiện cây kèm thời lượng, gọn như Langfuse. */
export function SpanList({ tree, totalMs, mode, locale }: { tree: SpanTree; totalMs: number; mode: 'timeline' | 'tree'; locale: string }) {
  const { t } = useTranslation();
  const total = Math.max(totalMs, 1);
  const columns = mode === 'timeline' ? ROW_COLUMNS : 'grid-cols-[minmax(0,1fr)_64px]';
  return (
    <>
      {mode === 'timeline' ? (
        <div className={`grid ${ROW_COLUMNS} items-end gap-2.5 text-xs text-[var(--muted-foreground)]`} aria-hidden="true">
          <span />
          <div className="flex justify-between">{TICKS.map((tick) => <span key={tick}>{formatMs(Math.round((totalMs * tick) / 100), locale)}</span>)}</div>
          <span />
        </div>
      ) : null}
      {tree.visible.length === 0 ? <p className="text-sm text-[var(--muted-foreground)]">{t('admin.trace.noMatch')}</p> : null}
      <ul role="tree" aria-label={t('admin.trace.treeLabel')} className="divide-y divide-[var(--border)]">
        {tree.visible.map((span) => {
          const hasChildren = (tree.childCount.get(span.span_id) ?? 0) > 0;
          const isCollapsed = tree.collapsed.has(span.span_id);
          const isSelected = span.span_id === tree.selectedId;
          return (
            <li key={span.span_id} role="treeitem" aria-level={span.depth + 1} aria-selected={isSelected} aria-expanded={hasChildren ? !isCollapsed : undefined}
              className={`py-1 text-[13px] ${isSelected ? 'bg-[var(--sidebar)]' : ''}`}>
              <div className={`grid ${columns} items-center gap-2.5`}>
                <div className="flex min-w-0 items-center gap-1" style={{ paddingLeft: span.depth * 14 }}>
                  {hasChildren ? (
                    <button type="button" className="w-4 flex-none text-[var(--muted-foreground)]" aria-label={t(isCollapsed ? 'admin.trace.expand' : 'admin.trace.collapse', { name: span.name })} onClick={() => tree.toggleCollapsed(span.span_id)}>
                      <span aria-hidden="true">{isCollapsed ? '▸' : '▾'}</span>
                    </button>
                  ) : <span className="w-4 flex-none" />}
                  <button type="button" className="flex min-w-0 flex-1 items-center gap-1.5 text-left" onClick={() => tree.setSelectedId(span.span_id)} aria-label={t('admin.trace.select', { name: span.name })}>
                    {mode === 'tree' ? <span className={`h-2 w-2 flex-none rounded-full ${DOT_CLASS[span.status]}`} aria-hidden="true" /> : null}
                    <span className="flex-none rounded border border-[var(--border)] px-1 text-[10px] uppercase tracking-wide text-[var(--muted-foreground)]">{t(`admin.trace.kind.${span.kind}`)}</span>
                    <span className="truncate" title={span.name}>{span.name}</span>
                    {isCollapsed && hasChildren ? <span className="flex-none text-xs text-[var(--muted-foreground)]">+{tree.childCount.get(span.span_id)}</span> : null}
                  </button>
                </div>
                {mode === 'timeline' ? (
                  <div className="relative h-3 rounded bg-[var(--sidebar)]" aria-hidden="true"
                    style={{ backgroundImage: 'linear-gradient(to right, var(--border) 1px, transparent 1px)', backgroundSize: '25% 100%' }}>
                    <div className={`absolute inset-y-0.5 rounded ${BAR_CLASS[span.status]}`}
                      style={{ left: `${(span.offset_ms / total) * 100}%`, width: `${Math.max((span.duration_ms / total) * 100, 0.8)}%` }} />
                  </div>
                ) : null}
                <div className="text-right tabular-nums text-[var(--muted-foreground)]">
                  <span className="sr-only">{t(`admin.trace.status.${span.status}`)} </span>{span.duration_ms ? formatMs(span.duration_ms, locale) : '—'}
                </div>
              </div>
              {span.error_code && !isSelected ? <div className="mono text-xs text-[var(--red)]" style={{ paddingLeft: span.depth * 14 + 24 }}>{span.error_code}</div> : null}
            </li>
          );
        })}
      </ul>
    </>
  );
}

/** Chi tiết của bước đang chọn: chỉ cấu trúc và số đo, không có nội dung. */
export function Detail({ span, spans, total, locale }: { span: Span; spans: Span[]; total: number; locale: string }) {
  const { t } = useTranslation();
  const parent = spans.find((item) => item.span_id === span.parent_span_id);
  const children = spans.filter((item) => item.parent_span_id === span.span_id).length;
  const share = total > 0 ? Math.round((span.duration_ms / total) * 1000) / 10 : 0;
  const rows: [string, React.ReactNode][] = [
    [t('admin.trace.detail.kind'), t(`admin.trace.kind.${span.kind}`)],
    [t('admin.trace.detail.status'), t(`admin.trace.status.${span.status}`)],
    [t('admin.trace.detail.start'), `+${formatMs(span.offset_ms, locale)}`],
    [t('admin.trace.detail.duration'), `${formatMs(span.duration_ms, locale)} (${share.toLocaleString(locale)}%)`],
    [t('admin.trace.detail.tokens'), span.tokens === null || span.tokens === undefined ? '—' : span.tokens.toLocaleString(locale)],
    [t('admin.trace.detail.parent'), parent ? <span className="mono">{parent.name}</span> : '—'],
    [t('admin.trace.detail.children'), children],
    [t('admin.trace.detail.error'), span.error_code ? <span className="mono text-[var(--red)]">{span.error_code}</span> : '—'],
  ];
  return (
    <section aria-label={t('admin.trace.detail.title')} className="rounded-lg border border-[var(--border)] p-3">
      <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold">
        <span>{t('admin.trace.detail.title')}</span><span className="mono truncate font-normal text-[var(--muted-foreground)]" title={span.name}>{span.name}</span>
      </h3>
      <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-xs">
        {rows.map(([label, value]) => (<React.Fragment key={label}><dt className="text-[var(--muted-foreground)]">{label}</dt><dd className="break-all">{value}</dd></React.Fragment>))}
      </dl>
    </section>
  );
}
