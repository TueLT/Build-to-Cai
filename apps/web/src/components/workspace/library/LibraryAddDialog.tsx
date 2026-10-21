import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  addLibraryTemplate, asApiError, previewLibraryAdd, type ApiError, type LibraryAddReceipt, type TemplateImportPreview,
} from '../../../api/client';
import { ApiErrorBanner } from '../../common/ApiStateBanner';
import { Modal } from '../../common/Modal';
import { toastSuccess } from '../../common/Toaster';
import { TemplatePlanView, planApplicable, planCopyId } from '../BundleDialogs';

/**
 * Thêm một mục danh mục vào tổ chức (Spec 162 §2): mở là xem trước ngay (không ghi gì), cùng hình xem trước nhập gói
 * (mới, version mới kèm khác biệt, không đổi, org đang chạy → nhập thành bản sao). Thêm gửi lại digest đã xem trước;
 * danh mục đổi giữa chừng (409 `catalog_changed`) thì xem trước lại bản mới nhất và báo.
 */
export function LibraryAddDialog({ devUser, entryId, title, asTemplateId, onClose, onAdded }: {
  devUser: string;
  entryId: string;
  title: string;
  /** Id bản sao đã thêm trước đó (cập nhật bản sao thay vì Template gốc). */
  asTemplateId?: string;
  onClose: () => void;
  onAdded: (receipt: LibraryAddReceipt) => void;
}) {
  const { t } = useTranslation();
  const [preview, setPreview] = useState<TemplateImportPreview | null>(null);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState<'reading' | 'adding' | null>('reading');
  const [error, setError] = useState<ApiError | null>(null);
  const [changed, setChanged] = useState(false);

  const check = async (asId?: string) => {
    setBusy('reading');
    setError(null);
    try {
      setPreview(await previewLibraryAdd(entryId, asId, { devUser }));
    } catch (cause) {
      setPreview(null);
      setError(asApiError(cause));
    } finally {
      setBusy(null);
    }
  };
  // Xem trước một lần khi mở.
  useEffect(() => { void check(asTemplateId); }, [entryId]);

  const submit = async () => {
    if (!preview || !planApplicable(preview)) return;
    setBusy('adding');
    setError(null);
    setChanged(false);
    try {
      const receipt = await addLibraryTemplate(entryId, {
        expected_digest: preview.bundle_digest,
        expected_version: preview.current_version ?? null,
        as_template_id: planCopyId(preview) ?? null,
        note: note.trim() || null,
      }, { devUser });
      toastSuccess(t('library.addDialog.added', { name: receipt.name, version: receipt.version }));
      onAdded(receipt);
    } catch (cause) {
      const failure = asApiError(cause);
      if (failure.code === 'catalog_changed') {
        setChanged(true);
        await check(planCopyId(preview));
        return;
      }
      setError(failure);
      setBusy(null);
    }
  };

  const applicable = preview !== null && planApplicable(preview);
  return (
    <Modal isOpen onClose={() => { if (busy !== 'adding') onClose(); }} size="lg" title={t('library.addDialog.title')}
      description={title}
      footer={(
        <>
          <button type="button" className="btn" disabled={busy === 'adding'} onClick={onClose}>{t('library.addDialog.cancel')}</button>
          <button type="button" className="btn primary" disabled={!applicable || busy !== null} onClick={() => void submit()}>
            {busy === 'adding' ? t('library.addDialog.submitting') : t('library.addDialog.submit', { version: preview?.next_version ?? 1 })}
          </button>
        </>
      )}>
      <div className="space-y-4 text-sm">
        {busy === 'reading' ? <p role="status" className="text-xs text-[var(--muted-foreground)]">{t('library.addDialog.reading')}</p> : null}
        {changed ? <p role="status" className="text-xs text-[var(--amber)]">{t('library.addDialog.changed')}</p> : null}
        {error ? <ApiErrorBanner error={error} /> : null}
        {preview ? (
          <TemplatePlanView preview={preview} disabled={busy !== null} onCheckCopy={(asId) => void check(asId)}
            note={note} onNoteChange={setNote} copyLabel={t('library.addDialog.copy')}
            issuesTitle={(count) => t('library.addDialog.issues', { count })} />
        ) : null}
      </div>
    </Modal>
  );
}
