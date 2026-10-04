import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { getRunSandboxExecutions, type RunView, type SandboxExecutionsView } from '../../api/client';
import { useRefDisplay } from './identityDisplay';
import { MorphIcon } from '../common/MorphIcon';
import { ChevronDown, ChevronRight, SquareTerminal } from 'lucide';

/**
 * Các lần chạy code trong sandbox của một run (Spec 024 §4, UI tối thiểu): mặc định chỉ hiện số lần chạy và ghi chú
 * "phân tích thăm dò"; mở rộng mới thấy code + output theo từng lần chạy. Code/output bị ẩn khi viewer không còn
 * quyền đọc nguồn (`withheld`). Ảnh/biểu đồ sandbox sinh ra không hiển thị (ngoài phạm vi), chỉ liệt kê tên file.
 */
export function SandboxPanel({ run, devUser, callIds }: {
  run: RunView;
  devUser: string;
  /** Chỉ các lần chạy này (khung luồng: thẻ code nằm trong nhóm bước nơi các lần chạy xảy ra — mục E). */
  callIds?: readonly string[];
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const [view, setView] = useState<SandboxExecutionsView | null>(null);
  const [error, setError] = useState(false);
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    getRunSandboxExecutions(run.run_id, { devUser, signal: controller.signal })
      .then((next) => { setView(next); setError(false); })
      .catch((cause) => {
        if (controller.signal.aborted || (cause instanceof DOMException && cause.name === 'AbortError')) return;
        setError(true);
      });
    return () => controller.abort();
  }, [run.run_id, run.version, run.status, devUser]);

  if (error && !view) {
    return <div role="alert" className="text-xs text-[var(--red)]">{t('sandbox.loadError')}</div>;
  }
  const items = (view?.items ?? []).filter((item) => !callIds || callIds.includes(item.call_id));
  if (!view || items.length === 0) return null;
  const agent = refDisplay(run.agent_ref).label;

  return (
    <section aria-label={t('sandbox.region', { name: agent })}
      className="rounded-xl border border-[var(--border)] bg-[var(--card)] p-4">
      <header className="flex flex-wrap items-center gap-2">
        <MorphIcon icon={SquareTerminal} size={16} className="text-[var(--blue)]" />
        <h3 className="text-sm font-bold text-[var(--foreground)]">{t('sandbox.title')}</h3>
        <span className="rounded-full bg-[var(--secondary)] px-2 py-0.5 text-[11px]" title={run.agent_ref}>{agent}</span>
        <span className="text-[11px] text-[var(--muted-foreground)]">{t('sandbox.count', { count: items.length })}</span>
      </header>
      <p className="mt-1 text-[11px] text-[var(--muted-foreground)]">{t('sandbox.exploratory')}</p>
      <button type="button" className="mt-2 flex items-center gap-1 text-xs font-medium text-[var(--blue)]"
        aria-expanded={expanded} onClick={() => setExpanded((value) => !value)}>
        <MorphIcon icon={expanded ? ChevronDown : ChevronRight} size={14} />
        {expanded ? t('sandbox.hide') : t('sandbox.show')}
      </button>
      {expanded && (
        <ol className="mt-2 space-y-3">
          {items.map((item, index) => {
            const output = (item.outputs ?? []).map((part) => part.logs).join('\n');
            return (
              <li key={item.call_id} aria-label={t('sandbox.call', { index: index + 1 })}
                className="rounded-lg border border-[var(--border)] p-3">
                <div className="flex flex-wrap gap-2 text-[11px] text-[var(--muted-foreground)]">
                  <span className="font-semibold text-[var(--foreground)]">{t('sandbox.call', { index: index + 1 })}</span>
                  <span>{t('sandbox.status', { status: item.status })}</span>
                  <span>{t('sandbox.duration', { seconds: (item.duration_ms / 1000).toFixed(1) })}</span>
                  <code className="break-all">{item.source_id}</code>
                </div>
                {item.withheld ? (
                  <p className="mt-2 text-xs text-[var(--muted-foreground)]">{t('sandbox.withheld')}</p>
                ) : (
                  <>
                    <div className="mt-2 text-[10px] font-bold uppercase tracking-wide text-[var(--blue)]">{t('sandbox.code')}</div>
                    <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-words rounded bg-[var(--secondary)] p-2 text-xs"
                      data-testid="sandbox-code">{item.code}</pre>
                    <div className="mt-2 text-[10px] font-bold uppercase tracking-wide text-[var(--blue)]">{t('sandbox.output')}</div>
                    {output ? (
                      <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-words rounded bg-[var(--secondary)] p-2 text-xs"
                        data-testid="sandbox-output">{output}</pre>
                    ) : (
                      <p className="mt-1 text-xs text-[var(--muted-foreground)]">{t('sandbox.noOutput')}</p>
                    )}
                  </>
                )}
                {(item.files ?? []).length > 0 && (
                  <p className="mt-2 text-[11px] text-[var(--muted-foreground)]">
                    {t('sandbox.files', { names: (item.files ?? []).map((file) => file.name).join(', ') })}
                  </p>
                )}
                {(item.produced_files ?? []).length > 0 && (
                  <p className="mt-1 text-[11px] text-[var(--muted-foreground)]">
                    {t('sandbox.produced', { names: (item.produced_files ?? []).map((file) => file.name).join(', ') })}
                  </p>
                )}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
