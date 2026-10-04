/**
 * "Chi tiết & nguồn" dưới câu trả lời (Spec 054 §4): observation, giả thuyết, giới hạn (`Message.report`, dữ liệu cấu
 * trúc — không nối vào chữ của tin) và nguồn của tin, thu gọn mặc định. Câu trả lời (`text`) là summary render markdown
 * đầy đủ ở phía trên.
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { Message } from '../../api/client';
import { MorphIcon } from '../common/MorphIcon';
import { ChevronDown } from 'lucide';
import { MessageSources, distinctSources } from './MessageSources';
import { stripCitations } from './displayText';

type Report = NonNullable<Message['report']>;

export function MessageDetails({ report, sources, hiddenIds = [], devUser, humanize = (text) => text }: {
  report?: Report | null;
  sources: Message['source_refs'];
  hiddenIds?: readonly string[];
  devUser: string;
  /** Đổi id agent/member trong câu thành tên hiển thị (Spec 054 §6). */
  humanize?: (text: string) => string;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const observations = report?.observations ?? [];
  const hypotheses = report?.hypotheses ?? [];
  const limitations = report?.limitations ?? [];
  const visible = distinctSources(sources, hiddenIds);
  if (!observations.length && !hypotheses.length && !limitations.length && !visible.length) return null;
  const text = (value: string) => humanize(stripCitations(value));
  const heading = 'text-[11px] font-semibold uppercase tracking-wide text-[var(--muted-foreground)]';
  return (
    <div role="group" aria-label={t('details.region')} className="w-full text-xs">
      <button type="button" data-testid="details-toggle" aria-expanded={open} onClick={() => setOpen((value) => !value)}
        className="inline-flex items-center gap-1 rounded-full border border-[var(--border)] px-2 py-0.5 text-[11px] text-[var(--muted-foreground)] transition hover:bg-[var(--secondary)] hover:text-[var(--foreground)]">
        <span>
          {visible.length > 0 ? `${t('details.toggle')} · ${t('sources.count', { count: visible.length })}` : t('details.toggle')}
        </span>
        <MorphIcon icon={ChevronDown} size={11} className={`transition-transform ${open ? '' : '-rotate-90'}`} />
      </button>
      {open && (
        <div data-testid="details-body" className="mt-2 space-y-3 border-l border-[var(--border)] pl-3 leading-5">
          {observations.length > 0 && (
            <section aria-label={t('details.observations')}>
              <p className={heading}>{t('details.observations')}</p>
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[var(--foreground)]">
                {observations.map((item, index) => (
                  <li key={`o-${index}`}>
                    {text(item.statement)}
                    {item.claim_type === 'metric' && (
                      <span className="ml-1.5 rounded bg-[var(--secondary)] px-1 text-[10px] text-[var(--muted-foreground)]">
                        {t('details.metric')}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}
          {hypotheses.length > 0 && (
            <section aria-label={t('details.hypotheses')}>
              <p className={heading}>{t('details.hypotheses')}</p>
              <ul className="mt-1 list-disc space-y-1 pl-4 text-[var(--foreground)]">
                {hypotheses.map((item, index) => (
                  <li key={`h-${index}`}>
                    {text(item.statement)}
                    {item.basis && <div className="text-[var(--muted-foreground)]">{t('details.basis', { text: text(item.basis) })}</div>}
                    {item.needs_verification && (
                      <div className="text-[var(--muted-foreground)]">{t('details.verify', { text: text(item.needs_verification) })}</div>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}
          {limitations.length > 0 && (
            <section aria-label={t('details.limitations')}>
              <p className={heading}>{t('details.limitations')}</p>
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[var(--foreground)]">
                {limitations.map((item, index) => <li key={`l-${index}`}>{text(item)}</li>)}
              </ul>
            </section>
          )}
          <MessageSources sources={sources} devUser={devUser} hiddenIds={hiddenIds} collapsed={false} />
        </div>
      )}
    </div>
  );
}
