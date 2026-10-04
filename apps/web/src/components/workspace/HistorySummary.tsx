import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  listConversationSummaries, type ConversationSummaryView, type Message, type RequestView,
} from '../../api/client';
import type { TimelineEntry } from './conversationTimeline';

/**
 * Tóm tắt hội thoại (Spec 055 §7): mốc "Đã tóm tắt N lượt trước · Xem bản tóm tắt" đặt sau tin cuối đã được tóm (xem được,
 * không sửa; tin gốc vẫn nằm trong hội thoại) và dòng "Đang tóm tắt hội thoại…" khi lượt đang chờ tóm tắt.
 */

/** Bản tóm tắt mới nhất của mỗi agent đích; đọc lại khi history hoặc trạng thái request đổi. Lỗi đọc: giữ bản cũ. */
export function useConversationSummaries(conversationId: string | null, devUser: string, history: Message[],
  requests: RequestView[]): ConversationSummaryView[] {
  const [summaries, setSummaries] = useState<ConversationSummaryView[]>([]);
  const refreshKey = `${history.length}:${requests.map((request) => `${request.status}${request.summarizing ? '*' : ''}`).join(',')}`;
  useEffect(() => { setSummaries([]); }, [conversationId]);
  useEffect(() => {
    if (!conversationId) return;
    const controller = new AbortController();
    listConversationSummaries(conversationId, { devUser, signal: controller.signal })
      .then((page) => setSummaries(page.items))
      .catch(() => { /* mốc tóm tắt là phụ: lỗi đọc không làm hỏng hội thoại */ });
    return () => controller.abort();
  }, [conversationId, devUser, refreshKey]);
  return summaries;
}

/** Mốc đặt sau mục cuối của dòng thời gian có tin `sequence <= covers_through_sequence`. */
export function summaryMarkerPositions(entries: TimelineEntry[],
  summaries: ConversationSummaryView[]): Map<string, ConversationSummaryView[]> {
  const positions = new Map<string, ConversationSummaryView[]>();
  for (const summary of summaries) {
    let key: string | undefined;
    for (const entry of entries) {
      // Spec 055 §3: thẻ việc của các lượt đã tóm cũng đứng trước mốc.
      // Câu tiến độ của agent gốc nằm trong dòng lượt của đoạn (khối hoạt động): mốc theo câu mới nhất của nó.
      const message = entry.kind === 'message' || entry.kind === 'plan' || entry.kind === 'task'
        ? entry.message : entry.kind === 'activity' ? entry.notes[entry.notes.length - 1] : undefined;
      if (message && message.sequence <= summary.covers_through_sequence) key = entry.key;
    }
    if (key) positions.set(key, [...(positions.get(key) ?? []), summary]);
  }
  return positions;
}

export function HistorySummaryMarker({ summary, agentLabel }: { summary: ConversationSummaryView; agentLabel?: string }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const panelId = `history-summary-${summary.agent_id}-${summary.version}`;
  return (
    <div data-testid="history-summary-marker" className="flex flex-col gap-2">
      <div className="flex items-center gap-3 text-xs text-[var(--muted-foreground)]">
        <span aria-hidden="true" className="h-px flex-1 bg-[var(--border)]" />
        <span>
          {t('conversation.summary.marker', { count: summary.turns_covered })}
          {agentLabel ? ` (${agentLabel})` : ''}
          {' · '}
          <button type="button" aria-expanded={open} aria-controls={panelId} onClick={() => setOpen(!open)}
            className="underline decoration-[var(--border)] underline-offset-[3px] hover:text-[var(--foreground)] hover:decoration-current">
            {open ? t('conversation.summary.hide') : t('conversation.summary.view')}
          </button>
        </span>
        <span aria-hidden="true" className="h-px flex-1 bg-[var(--border)]" />
      </div>
      {open && (
        <section id={panelId} aria-label={t('conversation.summary.title')}
          className="rounded-lg border border-[var(--border)] bg-[var(--card)] p-3 text-[13px] leading-5">
          <p className="mb-2 text-xs text-[var(--muted-foreground)]">{t('conversation.summary.readOnly')}</p>
          {summary.lines.length === 0 ? (
            <p className="text-xs text-[var(--muted-foreground)]">{t('conversation.summary.empty')}</p>
          ) : (
            <ul className="space-y-1.5">
              {summary.lines.map((line, index) => (
                <li key={index} className="flex gap-2">
                  <span className="flex-none text-xs font-medium text-[var(--muted-foreground)]">
                    {t(`conversation.summary.kind.${line.kind}`)}
                  </span>
                  <span className="min-w-0 break-words text-[var(--foreground)]">{line.text}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </div>
  );
}

/** "Đang tóm tắt hội thoại…" cho request đang chờ tóm tắt (vượt ngưỡng cứng, chưa có run). */
export function SummarizingNotice({ requests }: { requests: RequestView[] }) {
  const { t } = useTranslation();
  if (!requests.some((request) => request.summarizing)) return null;
  return (
    <div role="status" data-testid="history-summarizing" className="flex items-center gap-2 px-5 text-[length:var(--chat-meta)] text-[var(--muted-foreground)]">
      <span aria-hidden="true" className="h-1.5 w-1.5 animate-pulse rounded-full bg-[var(--muted-foreground)]" />
      {t('conversation.summary.summarizing')}
    </div>
  );
}

/** Mục dòng thời gian kèm mốc tóm tắt ngay sau nó (nếu có). */
export function withSummaryMarkers(entry: TimelineEntry, node: React.ReactNode,
  positions: Map<string, ConversationSummaryView[]>, agentLabel?: (agentId: string) => string): React.ReactNode {
  const markers = positions.get(entry.key);
  if (!markers) return node;
  return (
    <React.Fragment key={`with-summary-${entry.key}`}>
      {node}
      {markers.map((summary) => (
        <div key={`summary-${summary.agent_id}-${summary.version}`} className="px-5 py-1.5">
          <HistorySummaryMarker summary={summary} agentLabel={agentLabel?.(summary.agent_id)} />
        </div>
      ))}
    </React.Fragment>
  );
}
