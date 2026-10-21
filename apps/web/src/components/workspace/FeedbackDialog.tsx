import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useLocation } from 'react-router-dom';
import { ApiError, submitFeedback, type FeedbackCategory } from '../../api/client';
import { BUILD } from '../../lib/buildInfo';
import { Modal } from '../common/Modal';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { toastSuccess } from '../common/Toaster';

const CATEGORIES: FeedbackCategory[] = ['bug', 'idea', 'other'];
const MESSAGE_MAX = 4000;

function chipClass(selected: boolean) {
  return `flex cursor-pointer items-center justify-center rounded-lg border px-3 py-2 text-sm transition-colors has-[:focus-visible]:ring-1 has-[:focus-visible]:ring-[var(--ring)] ${
    selected ? 'border-[var(--selected)] bg-[var(--selected-soft)] font-medium' : 'border-[var(--border)] hover:bg-[var(--secondary)]'}`;
}

/**
 * Hộp thoại "Gửi góp ý" (Spec 140 §7, D12; check E6): loại (lỗi, ý tưởng, khác) và nội dung; tự gửi kèm đường dẫn trang
 * đang mở (không query) và phiên bản web. Góp ý lưu trong deployment, admin đọc ở Quản trị › Góp ý. Quá 20 góp ý trong
 * 24 giờ thì báo ngay trong hộp thoại.
 */
export function FeedbackDialog({ open, onClose, devUser }: { open: boolean; onClose: () => void; devUser: string }) {
  const { t } = useTranslation();
  const { pathname } = useLocation();
  const [category, setCategory] = useState<FeedbackCategory>('idea');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  useEffect(() => {
    if (!open) return;
    setCategory('idea');
    setMessage('');
    setError(null);
  }, [open]);
  const valid = message.trim().length > 0;
  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!valid || busy) return;
    setBusy(true);
    setError(null);
    try {
      await submitFeedback({ category, message: message.trim(), page_path: pathname.slice(0, 500), app_version: BUILD.sha },
        { devUser });
      toastSuccess(t('feedback.sent'));
      onClose();
    } catch (cause) {
      setError(cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) }));
    } finally {
      setBusy(false);
    }
  };
  const formId = 'feedback-form';
  return (
    <Modal isOpen={open} onClose={onClose} title={t('feedback.title')} description={t('feedback.intro')} size="md" footer={
      <div className="flex items-center justify-end gap-2">
        <button type="button" className="btn ghost" onClick={onClose}>{t('feedback.cancel')}</button>
        <button type="submit" form={formId} className="btn primary" disabled={busy || !valid}>
          {busy ? t('feedback.sending') : t('feedback.send')}
        </button>
      </div>}>
      <form id={formId} onSubmit={(event) => void submit(event)}>
        <fieldset disabled={busy} className="min-w-0 space-y-4">
          {error && (error.code === 'feedback_rate_limited'
            ? <p role="alert" className="rounded-lg border border-[var(--amber)] bg-[var(--amber-soft)] p-3 text-sm">{t('feedback.rateLimited')}</p>
            : <ApiErrorBanner error={error} onRetry={() => setError(null)} />)}
          <div className="space-y-1.5">
            <span id="feedback-category" className="block text-xs font-medium text-[var(--muted-foreground)]">{t('feedback.category')}</span>
            <div role="radiogroup" aria-labelledby="feedback-category" className="grid grid-cols-3 gap-2">
              {CATEGORIES.map((value) => (
                <label key={value} className={chipClass(category === value)}>
                  <input type="radio" name="feedback-category" value={value} className="sr-only" checked={category === value}
                    onChange={() => setCategory(value)} />
                  {t(`feedback.categories.${value}`)}
                </label>
              ))}
            </div>
          </div>
          <label className="block space-y-1.5">
            <span className="block text-xs font-medium text-[var(--muted-foreground)]">{t('feedback.message')}</span>
            <textarea className="control block min-h-36 w-full" maxLength={MESSAGE_MAX} value={message} autoFocus
              placeholder={t(`feedback.placeholders.${category}`)} onChange={(event) => setMessage(event.target.value)} />
          </label>
          <p className="flex flex-wrap justify-between gap-2 text-xs text-[var(--muted-foreground)]">
            <span>{t('feedback.attached', { page: pathname, version: BUILD.sha })}</span>
            <span aria-hidden="true">{message.length}/{MESSAGE_MAX}</span>
          </p>
        </fieldset>
      </form>
    </Modal>
  );
}
