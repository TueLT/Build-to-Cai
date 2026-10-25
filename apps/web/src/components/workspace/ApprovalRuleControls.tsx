import { useId } from 'react';
import { useTranslation } from 'react-i18next';
import type { ApprovalView, RuleOfferBlocked } from '../../api/client';

type EditableField = NonNullable<ApprovalView['editable_fields']>[number];
type RuleOffer = NonNullable<ApprovalView['rule_offer']>;
type Edited = NonNullable<ApprovalView['edited']>;
type AutoReview = NonNullable<ApprovalView['auto_review']>;

/** Trường của effect giao việc có nhãn dịch sẵn; trường khác (đối số tool) dùng nhãn server trả (tiêu đề trong schema). */
const KNOWN_FIELDS = new Set(['title', 'summary', 'requested_followup']);

export function useFieldLabel(): (field: { path: string; label?: string }) => string {
  const { t } = useTranslation();
  return (field) => (KNOWN_FIELDS.has(field.path) ? t(`approval.edit.fields.${field.path}`) : field.label ?? field.path);
}

/** Các trường đã sửa (khác bản gốc) — chỉ những trường này đi trong `edits` của decision. */
export function changedEdits(fields: EditableField[], edits: Record<string, string>): Record<string, string> {
  return Object.fromEntries(fields.filter((field) => field.path in edits && edits[field.path] !== field.value)
    .map((field) => [field.path, edits[field.path]]));
}

/**
 * Spec 167 §6 (CV-10): sửa chữ của bản nháp trước khi duyệt. Người nhận, hành động và tool giữ nguyên; server kiểm lại bản
 * sửa như lúc agent đề xuất. Bản sửa chỉ đi cùng quyết định Duyệt.
 */
export function DraftEditor({ fields, edits, onChange, onDiscard, disabled, hasPreview }: {
  fields: EditableField[];
  edits: Record<string, string>;
  onChange: (path: string, value: string) => void;
  onDiscard: () => void;
  disabled: boolean;
  hasPreview: boolean;
}) {
  const { t } = useTranslation();
  const label = useFieldLabel();
  const id = useId();
  const changed = Object.keys(changedEdits(fields, edits)).length > 0;
  return (
    <section aria-label={t('approval.edit.title')}
      className="space-y-3 rounded-lg border border-[var(--selected)] bg-[var(--background)] p-3">
      <div>
        <h4 className="text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">{t('approval.edit.title')}</h4>
        <p className="mt-1 text-xs text-[var(--muted-foreground)]">{t('approval.edit.intro')}</p>
      </div>
      {fields.map((field, index) => {
        const fieldId = `${id}-${index}`;
        const value = edits[field.path] ?? field.value;
        return (
          <div key={field.path}>
            <label htmlFor={fieldId} className="mb-1 block font-medium">{label(field)}</label>
            {field.multiline ? (
              <textarea id={fieldId} rows={Math.min(10, Math.max(3, value.split('\n').length + 1))} value={value}
                disabled={disabled} onChange={(event) => onChange(field.path, event.target.value)}
                className="control w-full resize-y text-sm" />
            ) : (
              <input id={fieldId} type="text" value={value} maxLength={300} disabled={disabled}
                onChange={(event) => onChange(field.path, event.target.value)} className="control w-full text-sm" />
            )}
          </div>
        );
      })}
      {changed && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p role="status" className="text-xs text-[var(--decide)]">
            {t('approval.edit.changed')}{hasPreview ? ` ${t('approval.edit.previewOriginal')}` : ''}
          </p>
          <button type="button" className="btn ghost text-xs" onClick={onDiscard} disabled={disabled}>
            {t('approval.edit.discard')}
          </button>
        </div>
      )}
    </section>
  );
}

/**
 * Spec 167 §5 (AV-2): "Luôn cho phép việc này" khi chọn Duyệt — tạo quy tắc Tự cho phép cho agent + hành động này. Không
 * có offer thì nói lý do (ranh giới cứng: đăng bài, chi tiền, nhắn khách hàng, xóa, đổi quyền… luôn cần người duyệt).
 */
export function AlwaysAllowOption({ offer, blocked, checked, text, onToggle, onText, disabled }: {
  offer: RuleOffer | null | undefined;
  blocked: RuleOfferBlocked | null | undefined;
  checked: boolean;
  text: string;
  onToggle: (on: boolean) => void;
  onText: (value: string) => void;
  disabled: boolean;
}) {
  const { t } = useTranslation();
  const id = useId();
  if (!offer) {
    return blocked ? (
      <p className="text-xs text-[var(--muted-foreground)]" data-testid="always-allow-unavailable">
        {t('approval.alwaysAllow.unavailable', { reason: t(`approval.alwaysAllow.blocked.${blocked}`) })}
      </p>
    ) : null;
  }
  return (
    <div className="space-y-2 rounded-lg border border-[var(--border)] bg-[var(--background)] p-2.5">
      <label className="flex items-start gap-2 font-medium">
        <input type="checkbox" className="mt-0.5" checked={checked} disabled={disabled}
          aria-describedby={`${id}-hint`} onChange={(event) => onToggle(event.target.checked)} />
        <span>{t('approval.alwaysAllow.label')}</span>
      </label>
      <p id={`${id}-hint`} className="text-xs text-[var(--muted-foreground)]">{t('approval.alwaysAllow.hint')}</p>
      {checked && (
        <div>
          <label htmlFor={`${id}-text`} className="mb-1 block text-xs font-medium">{t('approval.alwaysAllow.text')}</label>
          <textarea id={`${id}-text`} rows={2} maxLength={300} value={text} disabled={disabled}
            onChange={(event) => onText(event.target.value)} className="control w-full resize-none text-xs" />
        </div>
      )}
    </div>
  );
}

/** Spec 167 §6: phiếu đã duyệt bản sửa — từng trường trước → sau. */
export function EditedSummary({ edited, fields }: { edited: Edited; fields: EditableField[] }) {
  const { t } = useTranslation();
  const label = useFieldLabel();
  const labels = new Map(fields.map((field) => [field.path, field.label]));
  const show = (value: unknown) => (value === null || value === undefined || value === '' ? '—' : String(value));
  return (
    <section aria-label={t('approval.edit.editedTitle')}
      className="space-y-2 rounded-lg border border-[var(--border)] bg-[var(--background)] p-3">
      <h4 className="text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">{t('approval.edit.editedTitle')}</h4>
      <dl className="space-y-2">
        {edited.fields.map((field) => (
          <div key={field.path}>
            <dt className="font-medium">{label({ path: field.path, label: labels.get(field.path) ?? field.path.replace(/^fields\./, '') })}</dt>
            <dd className="text-[var(--muted-foreground)]">
              <span className="block"><span className="font-medium">{t('approval.edit.before')}:</span> <del>{show(field.before)}</del></span>
              <span className="block text-[var(--foreground)]"><span className="font-medium">{t('approval.edit.after')}:</span> {show(field.after)}</span>
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

/** Lý do phiếu về bạn khi bộ duyệt tự động không duyệt (chặn, quy tắc Hỏi trước, chạm ngưỡng). */
export function AutoReviewNote({ review }: { review: AutoReview | null | undefined }) {
  const { t } = useTranslation();
  if (!review || !['block', 'ask', 'limit'].includes(review.verdict) || !review.reason) return null;
  return (
    <p role="note" className="rounded-lg border border-[var(--amber)]/40 bg-[var(--amber-soft)] p-2.5 text-xs">
      {t(`approval.autoReview.${review.verdict}`, { reason: review.reason })}
    </p>
  );
}
