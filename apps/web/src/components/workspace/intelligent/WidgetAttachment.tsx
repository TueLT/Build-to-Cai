import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Check, Pin, Sparkles } from 'lucide';
import { asApiError, fetchFileContent, pinWorkspaceWidget, type MessageAttachment } from '../../../api/client';
import { MorphIcon } from '../../common/MorphIcon';
import { HtmlCard } from './HtmlCard';
import { workspaceErrorMessage } from './useWorkspace';

/**
 * Thẻ widget agent dựng bằng tool `widget_render` (file `.widget.html` của hội thoại, dòng đầu là chú thích mang tiêu đề —
 * `backend/harness/runtime/types.py: widget_document`). Hiện dưới câu trả lời qua khung sandbox HtmlCard, kèm nút ghim vào
 * workspace: `POST /me/workspace/widgets {file_id, add_to_layout: true}` — server đọc file theo quyền của người dùng, lưu
 * thẻ (Spec 068); ghim lại cùng file trả thẻ đã có.
 */

export const WIDGET_FILE_SUFFIX = '.widget.html';
const HEADER = '<!--cai-widget ';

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

export function WidgetAttachment({ attachment, devUser, fallback }: {
  attachment: MessageAttachment; devUser: string; fallback: React.ReactNode;
}) {
  const { t } = useTranslation();
  const [card, setCard] = useState<{ title: string; html: string } | null>(null);
  const [failed, setFailed] = useState(false);
  const [pin, setPin] = useState<'idle' | 'saving' | 'pinned'>('idle');
  const [pinError, setPinError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetchFileContent(attachment.file_id, { devUser, signal: controller.signal })
      .then((blob) => blob.text())
      .then((text) => { if (!controller.signal.aborted) setCard(parseWidgetDocument(text)); })
      .catch((cause) => { if (!controller.signal.aborted && !(cause instanceof DOMException)) setFailed(true); });
    return () => controller.abort();
  }, [attachment.file_id, devUser]);

  const pinToWorkspace = async () => {
    setPin('saving');
    setPinError(null);
    try {
      await pinWorkspaceWidget({ file_id: attachment.file_id, add_to_layout: true }, { devUser });
      setPin('pinned');
    } catch (cause) {
      setPin('idle');
      setPinError(workspaceErrorMessage(asApiError(cause)));
    }
  };

  if (failed) return <>{fallback}</>;
  const title = card?.title || attachment.name.replace(WIDGET_FILE_SUFFIX, '');
  const pinned = pin === 'pinned';
  return (
    <section aria-label={title} data-testid="widget-attachment"
      className="w-full max-w-[720px] rounded-xl border border-[var(--border)] bg-[var(--card)]">
      <header className="flex items-center gap-2 px-4 pb-2 pt-3">
        <MorphIcon icon={Sparkles} size={13} className="flex-none text-[var(--purple)]" />
        <h3 className="min-w-0 flex-1 truncate text-sm font-semibold text-[var(--foreground)]">{title}</h3>
        <button type="button" disabled={!card || pin !== 'idle'} onClick={() => void pinToWorkspace()}
          className={`inline-flex flex-none items-center gap-1 rounded-full px-2.5 py-1 text-xs font-medium transition ${
            pinned ? 'bg-[var(--green-soft)] text-[var(--green)]' : 'border border-[var(--border)] text-[var(--foreground)] hover:bg-[var(--secondary)]'
          }`}>
          <MorphIcon icon={pinned ? Check : Pin} size={12} />
          {pinned ? t('intelligentWs.card.pinned') : pin === 'saving' ? t('intelligentWs.card.pinning') : t('intelligentWs.card.pin')}
        </button>
      </header>
      {pinError && <p role="alert" className="px-4 pb-2 text-xs text-[var(--red)]">{pinError}</p>}
      <div className="px-4 pb-4">
        {card ? <HtmlCard html={card.html} title={title} /> : (
          <div aria-busy="true" className="iw-shimmer h-24 rounded-lg" />
        )}
      </div>
    </section>
  );
}
