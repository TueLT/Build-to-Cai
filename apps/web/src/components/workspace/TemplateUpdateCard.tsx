import { useTranslation } from 'react-i18next';
import type { TemplateUpdateView } from '../../api/client';

/** Màu một dòng của unified diff (`+` thêm, `-` bỏ, `@@` vị trí); tiêu đề `---`/`+++` đã có ở nhãn mục nên bỏ. */
function lineClass(line: string): string {
  if (line.startsWith('+')) return 'bg-[var(--green-soft)] text-[var(--green)]';
  if (line.startsWith('-')) return 'bg-[var(--red-soft)] text-[var(--red)]';
  if (line.startsWith('@@')) return 'text-[var(--muted-foreground)]';
  return '';
}

type AccessWarning = NonNullable<TemplateUpdateView['access_warnings']>[number];

/**
 * Spec 095 §2: role chạy được agent nhưng chưa đọc được corpus của agent (`agent.execute` không kéo theo `readers`). Gộp
 * theo (role, agent), một dòng mỗi cặp; mô tả corpus ở tooltip. Chỉ là thông tin, không chặn duyệt.
 */
function AccessWarnings({ warnings }: { warnings: AccessWarning[] }) {
  const { t } = useTranslation();
  const groups = new Map<string, AccessWarning[]>();
  for (const item of warnings) {
    const key = `${item.role_id}:${item.agent_id}`;
    groups.set(key, [...(groups.get(key) ?? []), item]);
  }
  return (
    <div role="note" className="space-y-1 rounded bg-[var(--amber-soft)] px-2 py-1.5 text-[var(--amber)]" data-testid="template-update-access-warnings">
      <p className="font-semibold">{t('approval.templateUpdate.accessWarnings.title')}</p>
      <ul className="list-disc space-y-0.5 pl-4">
        {[...groups.entries()].map(([key, items]) => (
          <li key={key} title={items.map((item) => `${item.corpus_id}: ${item.corpus_description}`).join('\n')}
            data-testid="template-update-access-warning">
            {t('approval.templateUpdate.accessWarnings.gap', {
              role: items[0].role_title, agent: items[0].agent_name,
              corpora: items.map((item) => item.corpus_id).join(', '),
            })}
          </li>
        ))}
      </ul>
      <p>{t('approval.templateUpdate.accessWarnings.hint')}</p>
    </div>
  );
}

function DiffBlock({ label, change, diff }: { label: string; change: string; diff: string }) {
  const { t } = useTranslation();
  const lines = diff.split('\n').filter((line) => !line.startsWith('---') && !line.startsWith('+++'));
  return (
    <div className="space-y-1 border-t border-[var(--border)] pt-2" data-testid="template-update-file">
      <p className="flex items-center gap-2">
        <span className="badge">{t(`approval.templateUpdate.changes.${change}`)}</span>
        <span className="mono font-medium">{label}</span>
      </p>
      <pre className="max-h-72 overflow-auto rounded border border-[var(--border)] bg-[var(--background)] p-2 text-[11px] leading-5"
        aria-label={label}>
        {lines.map((line, index) => <div key={index} className={`whitespace-pre-wrap break-words ${lineClass(line)}`}>{line || ' '}</div>)}
      </pre>
    </div>
  );
}

/**
 * Thẻ duyệt `template_update` (Spec 065 §6, §7; Spec 090 §6): đề xuất của trợ lý quản trị sửa file Template — diff trước →
 * sau theo từng file (platform dựng lúc đề xuất trên Template `base_version`; một thẻ cho mọi file, duyệt thành một
 * version), ghi chú version và ticket được xử lý. Đề xuất trước Spec 090 (diff theo mục) vẫn hiện nhưng không áp được.
 * Luôn do con người duyệt; duyệt thì worker áp bằng quyền của người duyệt như khi tự lưu ở màn Template. Đề xuất cho Template
 * của space (`template_id`, org gốc không chạy nó, Spec 087 §11) ghi rõ tên Template và việc nâng version ở tab Spaces.
 * Cảnh báo quyền chưa đủ (Spec 095) nằm trên diff.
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
  const files = update.files ?? [];
  const items = update.items ?? [];
  const refs = update.ticket_refs ?? [];
  return (
    <section aria-label={t('approval.templateUpdate.title')} data-testid="template-update"
      className="space-y-2 rounded-xl bg-[var(--secondary)] px-3.5 py-2.5 text-xs">
      <h4 className="font-semibold">{t('approval.templateUpdate.title')}</h4>
      <p className="text-[var(--muted-foreground)]">
        {update.template_id
          ? t('approval.templateUpdate.introUnused', { name: update.template_name || update.template_id, version: update.base_version ?? '', count: files.length })
          : t('approval.templateUpdate.intro', { version: update.base_version ?? '', count: files.length || items.length })}
      </p>
      {files.length === 0 && items.length > 0 && (
        <p role="alert" className="rounded bg-[var(--red-soft)] px-2 py-1 text-[var(--red)]" data-testid="template-update-outdated">
          {t('approval.templateUpdate.outdated')}
        </p>
      )}
      {refs.length > 0 && <p data-testid="template-update-tickets">{t('approval.templateUpdate.tickets', { refs: refs.join(', ') })}</p>}
      {update.note && <p><span className="font-semibold">{t('approval.templateUpdate.note')}:</span> {update.note}</p>}
      {(update.access_warnings ?? []).length > 0 && <AccessWarnings warnings={update.access_warnings ?? []} />}
      {files.map((file) => <DiffBlock key={file.path} label={file.path} change={file.change} diff={file.diff} />)}
      {items.map((item) => {
        const label = item.id ? `${item.section}/${item.id}` : item.section;
        return <DiffBlock key={`${item.section}:${item.id ?? ''}`} label={label} change={item.change} diff={item.diff} />;
      })}
    </section>
  );
}
