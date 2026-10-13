import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Check, Pin, Sparkles } from 'lucide';
import { fetchFileContent, type MessageAttachment } from '../../../api/client';
import { MorphIcon } from '../../common/MorphIcon';
import { HtmlCard } from './HtmlCard';
import type { PoolItem, UserWidget } from './widgetSpec';

/**
 * Thẻ widget agent dựng bằng tool `widget_render` (file `.widget.html` của hội thoại, dòng đầu là chú thích mang tiêu đề —
 * `backend/harness/runtime/types.py: widget_document`). Hiện dưới câu trả lời qua khung sandbox HtmlCard, kèm nút ghim vào
 * workspace (bố cục workspace lưu ở trình duyệt, cùng khóa với IntelligentWorkspaceView).
 */

export const WIDGET_FILE_SUFFIX = '.widget.html';
const HEADER = '<!--cai-widget ';
const STORAGE_PREFIX = 'cai.intelligentWorkspace.v1:';

export function isWidgetAttachment(item: MessageAttachment): boolean {
  return !item.deleted && item.name.endsWith(WIDGET_FILE_SUFFIX);
}

export function parseWidgetDocument(content: string): { title: string; html: string } {
  const end = content.indexOf('-->\n');
  if (content.startsWith(HEADER) && end > 0) {
    try {
      const header = JSON.parse(content.slice(HEADER.length, end)) as { title?: unknown };
      return { title: typeof header.title === 'string' ? header.title : '', html: content.slice(end + 4) };
    } catch { /* dòng đầu hỏng: coi cả file là HTML */ }
  }
  return { title: '', html: content };
}

/** Ghim thẻ vào workspace của người dùng (đầu pool, cỡ vừa). Đã ghim (cùng file) thì không thêm lần nữa. */
export function pinWidgetToWorkspace(devUser: string, card: { fileId: string; title: string; html: string }): void {
  const key = STORAGE_PREFIX + devUser;
  let stored: { pool: PoolItem[]; widgets: UserWidget[] } | null = null;
  try {
    const raw = window.localStorage.getItem(key);
    stored = raw ? JSON.parse(raw) : null;
  } catch { /* bỏ qua, tạo mới */ }
  const pool = Array.isArray(stored?.pool) ? stored!.pool : [
    { id: 'platform:action', size: 'm' as const }, { id: 'platform:overview', size: 'm' as const },
    { id: 'platform:agents', size: 'l' as const },
  ];
  const widgets = Array.isArray(stored?.widgets) ? stored!.widgets : [];
  const id = `user:${card.fileId}`;
  if (widgets.some((item) => item.id === id)) return;
  const widget: UserWidget = {
    id, title: card.title, prompt: card.title, agentId: '', blocks: [], html: card.html,
    createdAt: new Date().toISOString(), status: 'ready',
  };
  try {
    window.localStorage.setItem(key, JSON.stringify({ ...stored, pool: [{ id, size: 'm' }, ...pool], widgets: [widget, ...widgets] }));
  } catch { /* trình duyệt chặn lưu: bỏ qua */ }
}

function isPinned(devUser: string, fileId: string): boolean {
  try {
    const stored = JSON.parse(window.localStorage.getItem(STORAGE_PREFIX + devUser) ?? 'null') as { pool?: PoolItem[] } | null;
    return Boolean(stored?.pool?.some((item) => item.id === `user:${fileId}`));
  } catch {
    return false;
  }
}

export function WidgetAttachment({ attachment, devUser, fallback }: {
  attachment: MessageAttachment; devUser: string; fallback: React.ReactNode;
}) {
  const { t } = useTranslation();
  const [card, setCard] = useState<{ title: string; html: string } | null>(null);
  const [failed, setFailed] = useState(false);
  const [pinned, setPinned] = useState(() => isPinned(devUser, attachment.file_id));

  useEffect(() => {
    const controller = new AbortController();
    fetchFileContent(attachment.file_id, { devUser, signal: controller.signal })
      .then((blob) => blob.text())
      .then((text) => { if (!controller.signal.aborted) setCard(parseWidgetDocument(text)); })
      .catch((cause) => { if (!controller.signal.aborted && !(cause instanceof DOMException)) setFailed(true); });
    return () => controller.abort();
  }, [attachment.file_id, devUser]);

  if (failed) return <>{fallback}</>;
  const title = card?.title || attachment.name.replace(WIDGET_FILE_SUFFIX, '');
  return (
    <section aria-label={title} data-testid="widget-attachment"
      className="w-full max-w-[720px] rounded-xl border border-[var(--border)] bg-[var(--card)]">
      <header className="flex items-center gap-2 px-4 pb-2 pt-3">
        <MorphIcon icon={Sparkles} size={13} className="flex-none text-[var(--purple)]" />
        <h3 className="min-w-0 flex-1 truncate text-sm font-semibold text-[var(--foreground)]">{title}</h3>
        <button type="button" disabled={!card || pinned}
          onClick={() => { if (card) { pinWidgetToWorkspace(devUser, { fileId: attachment.file_id, ...card }); setPinned(true); } }}
          className={`inline-flex flex-none items-center gap-1 rounded-full px-2.5 py-1 text-xs font-medium transition ${
            pinned ? 'bg-[var(--green-soft)] text-[var(--green)]' : 'border border-[var(--border)] text-[var(--foreground)] hover:bg-[var(--secondary)]'
          }`}>
          <MorphIcon icon={pinned ? Check : Pin} size={12} />
          {pinned ? t('intelligentWs.card.pinned') : t('intelligentWs.card.pin')}
        </button>
      </header>
      <div className="px-4 pb-4">
        {card ? <HtmlCard html={card.html} title={title} /> : (
          <div aria-busy="true" className="iw-shimmer h-24 rounded-lg" />
        )}
      </div>
    </section>
  );
}
