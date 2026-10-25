import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Download } from 'lucide';
import { fetchFileContent, getFilePreview, isApiError, type FilePreviewView, type MessageAttachment } from '../../api/client';
import { formatBytes } from '../../lib/numbers';
import { Markdown } from '../common/Markdown';
import { Modal } from '../common/Modal';
import { MorphIcon } from '../common/MorphIcon';
import { Skeleton } from '../common/Loading';
import { HtmlPreview, isHtmlPreviewable } from './HtmlPreview';

/**
 * Xem trước file agent tạo (Spec 140 §8b, CV-12): hộp thoại mở từ thẻ file dưới câu trả lời. Bảng hiện cột và các dòng
 * đầu, chữ/tài liệu hiện phần đầu (Markdown, JSON định dạng lại, chữ thường), ảnh hiện cỡ lớn, HTML như thẻ HTML; loại
 * khác chỉ nói tải về. Nút tải xuống luôn có ở chân hộp thoại.
 */

function PreviewImage({ attachment, devUser }: { attachment: MessageAttachment; devUser: string }) {
  const { t } = useTranslation();
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    let objectUrl: string | null = null;
    fetchFileContent(attachment.file_id, { devUser, inline: true, signal: controller.signal })
      .then((blob) => {
        if (typeof URL.createObjectURL !== 'function') return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      .catch((cause) => { if (!controller.signal.aborted && !(cause instanceof DOMException)) setFailed(true); });
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [attachment.file_id, devUser]);
  if (failed) return <p role="alert" className="text-sm text-[var(--muted-foreground)]">{t('files.preview.failed')}</p>;
  if (!url) return <Skeleton className="h-64 w-full rounded-lg" />;
  return <img src={url} alt={attachment.name} className="mx-auto max-h-[65vh] max-w-full rounded-lg border border-[var(--border)] object-contain" />;
}

function PreviewTable({ table }: { table: NonNullable<FilePreviewView['table']> }) {
  const { t } = useTranslation();
  const columns = table.columns ?? [];
  const rows = table.rows ?? [];
  const sheets = table.sheets ?? [];
  return (
    <div className="space-y-2">
      <div className="max-h-[60vh] overflow-auto rounded-lg border border-[var(--border)]">
        <table className="w-full border-collapse text-xs">
          <thead className="sticky top-0 bg-[var(--secondary)]">
            <tr>{columns.map((column, index) => (
              <th key={index} scope="col" className="whitespace-nowrap border-b border-[var(--border)] px-2.5 py-1.5 text-left font-medium">
                {column}
              </th>
            ))}</tr>
          </thead>
          <tbody>
            {rows.map((row, rowIndex) => (
              <tr key={rowIndex} className="border-b border-[var(--border)] last:border-b-0">
                {columns.map((_, index) => (
                  <td key={index} className="max-w-[16rem] truncate px-2.5 py-1.5 tabular-nums" title={row[index] ?? ''}>{row[index] ?? ''}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-[var(--muted-foreground)]">
        {t('files.preview.rows', { shown: rows.length, total: table.row_count })}
        {sheets.length > 1 && <> · {t('files.preview.sheets', { count: sheets.length })}</>}
      </p>
    </div>
  );
}

function PreviewText({ text }: { text: NonNullable<FilePreviewView['text']> }) {
  const { t } = useTranslation();
  let body: React.ReactNode;
  if (text.format === 'markdown') {
    body = <Markdown className="text-sm">{text.content}</Markdown>;
  } else {
    let shown = text.content;
    if (text.format === 'json' && !text.truncated) {
      try { shown = JSON.stringify(JSON.parse(text.content), null, 2); } catch { /* JSON hỏng: hiện như chữ thường */ }
    }
    body = <pre className="whitespace-pre-wrap break-words font-mono text-xs leading-5">{shown}</pre>;
  }
  return (
    <div className="space-y-2">
      <div data-testid="file-preview-text" className="max-h-[60vh] overflow-auto rounded-lg border border-[var(--border)] bg-[var(--card)] p-3">
        {body}
      </div>
      {(text.truncated || text.pages) ? (
        <p className="text-xs text-[var(--muted-foreground)]">
          {text.pages ? t('files.pages', { count: text.pages }) : null}
          {text.pages && text.truncated ? ' · ' : null}
          {text.truncated ? t('files.preview.truncated', {
            shown: text.content.length.toLocaleString(), total: text.chars.toLocaleString() }) : null}
        </p>
      ) : null}
    </div>
  );
}

export function FilePreviewDialog({ attachment, devUser, onClose, onDownload }: {
  attachment: MessageAttachment;
  devUser: string;
  onClose: () => void;
  onDownload: () => void;
}) {
  const { t } = useTranslation();
  const [preview, setPreview] = useState<FilePreviewView | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    getFilePreview(attachment.file_id, { devUser, signal: controller.signal })
      .then(setPreview)
      .catch((cause) => {
        if (controller.signal.aborted || cause instanceof DOMException) return;
        setError(isApiError(cause) && cause.code === 'file_deleted' ? t('files.deleted') : t('files.preview.failed'));
      });
    return () => controller.abort();
  }, [attachment.file_id, devUser, t]);

  let body: React.ReactNode;
  if (error) body = <p role="alert" className="text-sm text-[var(--muted-foreground)]">{error}</p>;
  else if (!preview) {
    body = (
      <div role="status" aria-label={t('files.preview.loading', { name: attachment.name })} className="space-y-2">
        <Skeleton className="h-4 w-2/3" /><Skeleton className="h-4 w-1/2" /><Skeleton className="h-40 w-full" />
      </div>
    );
  } else if (preview.preview === 'table' && preview.table) body = <PreviewTable table={preview.table} />;
  else if (preview.preview === 'text' && preview.text) body = <PreviewText text={preview.text} />;
  else if (preview.preview === 'image') body = <PreviewImage attachment={attachment} devUser={devUser} />;
  else if (preview.preview === 'html') {
    body = isHtmlPreviewable(attachment) ? (
      <HtmlPreview attachment={attachment} devUser={devUser} sizeLabel={formatBytes(attachment.size_bytes)}
        onDownload={onDownload} fallback={<p className="text-sm text-[var(--muted-foreground)]">{t('files.preview.failed')}</p>} />
    ) : <p className="text-sm text-[var(--muted-foreground)]">{t('files.preview.tooLarge')}</p>;
  } else body = <p className="text-sm text-[var(--muted-foreground)]">{t('files.preview.unsupported')}</p>;

  return (
    <Modal isOpen onClose={onClose} size="xl" title={attachment.name} description={formatBytes(attachment.size_bytes)}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('files.preview.close')}</button>
          <button type="button" className="btn primary inline-flex items-center gap-1.5" onClick={onDownload}
            aria-label={t('files.download', { name: attachment.name })}>
            <MorphIcon icon={Download} size={14} />{t('files.downloadAction')}
          </button>
        </>
      )}>
      {body}
    </Modal>
  );
}
