import { useTranslation } from 'react-i18next';
import type { TemplateUpdateView } from '../../api/client';

/** Màu một dòng của unified diff (`+` thêm, `-` bỏ, `@@` vị trí); tiêu đề `---`/`+++` đã có ở nhãn mục nên bỏ. */
function lineClass(line: string): string {
  if (line.startsWith('+')) return 'bg-[var(--green-soft)] text-[var(--green)]';
  if (line.startsWith('-')) return 'bg-[var(--red-soft)] text-[var(--red)]';
  if (line.startsWith('@@')) return 'text-[var(--muted-foreground)]';
  return '';
}

/**
 * Thẻ duyệt `template_update` (Spec 065 §6, §7): đề xuất của trợ lý quản trị thay các mục Template — diff trước → sau
 * theo từng mục (platform dựng lúc đề xuất trên Template `base_version`), ghi chú version và ticket được xử lý. Luôn do
 * con người duyệt; duyệt thì worker áp bằng quyền của người duyệt như khi tự lưu ở màn Template.
 */
export function TemplateUpdateCard({ update }: { update: TemplateUpdateView }) {
  const { t } = useTranslation();
  if (update.status !== 'ok') {
    return (
      <p role="alert" className="rounded-xl bg-[var(--red-soft)] px-3.5 py-2 text-xs text-[var(--red)]" data-testid="template-update-unavailable">
        {t('approval.templateUpdate.unavailable', { code: update.code ?? '', message: update.message ?? '' })}
      </p>
    );
  }
  const items = update.items ?? [];
  const refs = update.ticket_refs ?? [];
  return (
    <section aria-label={t('approval.templateUpdate.title')} data-testid="template-update"
      className="space-y-2 rounded-xl bg-[var(--secondary)] px-3.5 py-2.5 text-xs">
      <h4 className="font-semibold">{t('approval.templateUpdate.title')}</h4>
      <p className="text-[var(--muted-foreground)]">{t('approval.templateUpdate.intro', { version: update.base_version ?? '' })}</p>
      {refs.length > 0 && <p data-testid="template-update-tickets">{t('approval.templateUpdate.tickets', { refs: refs.join(', ') })}</p>}
      {update.note && <p><span className="font-semibold">{t('approval.templateUpdate.note')}:</span> {update.note}</p>}
      {items.map((item) => {
        const label = item.id ? `${item.section}/${item.id}` : item.section;
        const lines = item.diff.split('\n').filter((line) => !line.startsWith('---') && !line.startsWith('+++'));
        return (
          <div key={`${item.section}:${item.id ?? ''}`} className="space-y-1 border-t border-[var(--border)] pt-2">
            <p className="flex items-center gap-2">
              <span className="badge">{t(`approval.templateUpdate.changes.${item.change}`)}</span>
              <span className="mono font-medium">{label}</span>
            </p>
            <pre className="max-h-72 overflow-auto rounded border border-[var(--border)] bg-[var(--background)] p-2 text-[11px] leading-5"
              aria-label={label}>
              {lines.map((line, index) => <div key={index} className={`whitespace-pre-wrap break-words ${lineClass(line)}`}>{line || ' '}</div>)}
            </pre>
          </div>
        );
      })}
    </section>
  );
}
