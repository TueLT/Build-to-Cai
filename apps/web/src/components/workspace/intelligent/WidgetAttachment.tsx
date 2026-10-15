import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Check, Pin } from 'lucide';
import { asApiError, fetchFileContent, pinWorkspaceWidget, type MessageAttachment } from '../../../api/client';
import { toast } from '../../common/Toaster';
import { MorphIcon } from '../../common/MorphIcon';
import { HtmlCard, type CardData } from './HtmlCard';
import { CardMenu, CardStamp } from './WidgetFrameParts';
import { workspaceErrorMessage } from './useWorkspace';
import { rebuildPrompt } from './widgetRuns';

/**
 * Thẻ widget agent dựng bằng tool `widget_render` (file `.widget.html` của hội thoại, dòng đầu là chú thích mang tiêu đề —
 * `backend/harness/runtime/types.py: widget_document`). Hiện dưới câu trả lời qua khung sandbox HtmlCard, kèm nút ghim vào
 * workspace: `POST /me/workspace/widgets {file_id, add_to_layout: true}` — server đọc file theo quyền của người dùng, lưu
 * thẻ (Spec 068); ghim lại cùng file trả thẻ đã có.
 *
 * Cùng khung với thẻ trên workspace (Spec 068 §8.3, `WidgetFrameParts`): tiêu đề, mốc số liệu, nút Ghim và menu ⋯ — không
 * prompt, agent hay version; rộng bằng cột câu trả lời. Cùng `HtmlCard` và cùng bộ component của thẻ, nên thẻ đã ghim trông
 * và tương tác y như ở đây.
 *
 * Thẻ có số liệu làm mới được (Spec 068 §7) mang số đầu ở dòng đầu file (`data`, `data_as_of`): thẻ vẽ từ `caiCard.data` kèm
 * mốc ngắn ở header. Ở đây không có nút Làm mới (ghim vào workspace để làm mới). Nút `data-cai-action` trong thẻ giao việc
 * cho agent đã dựng thẻ qua `onAction` (như gõ ở ô soạn của hội thoại này), và mục Dựng lại ở menu ⋯ gửi câu "Dựng lại"
 * (kèm file_id của thẻ này, giữ bố cục — §8.4) theo cùng đường đó.
 */

export const WIDGET_FILE_SUFFIX = '.widget.html';
const HEADER = '<!--cai-widget ';

export function isWidgetAttachment(item: MessageAttachment): boolean {
  return !item.deleted && item.name.endsWith(WIDGET_FILE_SUFFIX);
}

export interface WidgetDocument { title: string; html: string; data?: CardData; widgetKey?: string }

export function parseWidgetDocument(content: string): WidgetDocument {
  const end = content.indexOf('-->\n');
  if (content.startsWith(HEADER) && end > 0) {
    try {
      const header = JSON.parse(content.slice(HEADER.length, end)) as {
        title?: unknown; data?: unknown; data_as_of?: unknown; widget_key?: unknown;
      };
      const values = header.data;
      const hasData = typeof values === 'object' && values !== null && !Array.isArray(values) && Object.keys(values).length > 0;
      return {
        title: typeof header.title === 'string' ? header.title : '', html: content.slice(end + 4),
        ...(hasData ? { data: { values: values as Record<string, unknown>,
          dataAsOf: typeof header.data_as_of === 'string' ? header.data_as_of : null, errors: [] } } : {}),
        // Thẻ dựng từ thẻ Template của tổ chức (`widget_render widget_key`, §8.1): khung do Template viết.
        ...(typeof header.widget_key === 'string' && header.widget_key ? { widgetKey: header.widget_key } : {}),
      };
    } catch { /* dòng đầu hỏng: coi cả file là HTML */ }
  }
  return { title: '', html: content };
}

export function WidgetAttachment({ attachment, devUser, fallback, onAction }: {
  attachment: MessageAttachment; devUser: string; fallback: React.ReactNode;
  /** Nút `data-cai-action` và mục Dựng lại: giao việc cho agent đã dựng thẻ, trong hội thoại này; không truyền thì không làm gì. */
  onAction?: (prompt: string) => void;
}) {
  const { t } = useTranslation();
  const [card, setCard] = useState<WidgetDocument | null>(null);
  const [failed, setFailed] = useState(false);
  const [pin, setPin] = useState<'idle' | 'saving' | 'pinned'>('idle');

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
    try {
      await pinWorkspaceWidget({ file_id: attachment.file_id, add_to_layout: true }, { devUser });
      setPin('pinned');
    } catch (cause) {
      setPin('idle');
      toast(workspaceErrorMessage(asApiError(cause)), { severity: 'error' });
    }
  };

  if (failed) return <>{fallback}</>;
  const title = card?.title || attachment.name.replace(WIDGET_FILE_SUFFIX, '');
  const pinned = pin === 'pinned';
  return (
    <section aria-label={title} data-testid="widget-attachment"
      className="w-full min-w-0 rounded-xl border border-[var(--border)] bg-[var(--card)]">
      <header className="flex items-center gap-2 px-3 pb-1 pt-2.5">
        <h3 className="min-w-0 flex-1 truncate pl-1 text-sm font-semibold text-[var(--foreground)]">{title}</h3>
        <div className="flex flex-none items-center gap-0.5">
          <CardStamp asOf={card?.data?.dataAsOf ?? null} />
          <button type="button" disabled={!card || pin !== 'idle'} onClick={() => void pinToWorkspace()}
            className={`mx-1 inline-flex flex-none items-center gap-1 rounded-full px-2.5 py-1 text-xs font-medium transition ${
              pinned ? 'bg-[var(--green-soft)] text-[var(--green)]' : 'border border-[var(--border)] text-[var(--foreground)] hover:bg-[var(--secondary)]'
            }`}>
            <MorphIcon icon={pinned ? Check : Pin} size={12} />
            {pinned ? t('intelligentWs.card.pinned') : pin === 'saving' ? t('intelligentWs.card.pinning') : t('intelligentWs.card.pin')}
          </button>
          <CardMenu items={[{
            key: 'rebuild', label: t('intelligentWs.rerun'), hint: t('intelligentWs.rerunHint'), disabled: !card || !onAction,
            onSelect: () => onAction?.(rebuildPrompt({ title, fileId: attachment.file_id, widgetKey: card?.widgetKey })),
          }]} />
        </div>
      </header>
      <div className="px-4 pb-4 pt-2">
        {card ? <HtmlCard html={card.html} title={title} data={card.data} onAction={onAction} /> : (
          <div aria-busy="true" className="iw-shimmer h-24 rounded-lg" />
        )}
      </div>
    </section>
  );
}
