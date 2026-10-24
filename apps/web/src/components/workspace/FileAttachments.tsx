import React, { useEffect, useRef, useState } from 'react';
import { formatBytes } from '../../lib/numbers';
import { useTranslation } from 'react-i18next';
import {
  deleteConversationFile,
  fetchFileContent,
  isApiError,
  listConversationFiles,
  type ApiError,
  type ConversationFileView,
  type MessageAttachment,
} from '../../api/client';
import { isDocumentUpload, type ComposerAttachment } from '../../api/useConversation';
import { MorphIcon } from '../common/MorphIcon';
import { formatDateTime } from '../../lib/locale';
import { useRefDisplay } from './identityDisplay';
import { LoadingRegion, SkeletonList } from '../common/Loading';
import { HtmlPreview, isHtmlPreviewable } from './HtmlPreview';
import { FilePreviewDialog } from './FilePreview';
import { ArtifactAttachment, isArtifactAttachment } from './intelligent/ArtifactAttachment';
import { FileSpreadsheet, FileText, Image as ImageIcon, Trash2, X } from 'lucide';

/**
 * File tải lên hội thoại (Spec 026) trên web: chip trong khung soạn tin, file đính kèm trong tin nhắn (ảnh: thumbnail;
 * khác: biểu tượng + tên, bấm tải về), panel file của hội thoại để đính kèm lại. Nội dung tải qua API có danh tính
 * (không dùng URL trực tiếp vì cần header), rồi mở bằng object URL.
 */

function kindIcon(kind: string | undefined) {
  if (kind === 'image') return ImageIcon;
  if (kind === 'table') return FileSpreadsheet;
  return FileText;
}

/** Câu lỗi tải lên theo mã lỗi của API (sai loại, quá lớn, nội dung không khớp đuôi…). */
export function useUploadErrorText() {
  const { t } = useTranslation();
  return (error: ApiError | undefined, name: string) => {
    const code = error?.code ?? 'unknown';
    const known = ['file_type_not_allowed', 'file_too_large', 'file_content_mismatch', 'file_empty', 'file_encrypted',
      'file_unreadable', 'document_text_busy', 'too_many_attachments', 'attachment_invalid'];
    if (known.includes(code)) return t(`files.errors.${code}`, { name });
    return t('files.errors.other', { name, message: error?.message ?? '' });
  };
}

type TextMeta = ConversationFileView['text_meta'];

/** "12 trang" của tài liệu (Spec 169); không có số trang → rỗng. */
function usePagesText() {
  const { t } = useTranslation();
  return (meta: TextMeta | undefined) => (meta?.pages ? t('files.pages', { count: meta.pages }) : '');
}

/** Cảnh báo về chữ agent đọc được của PDF/DOCX: bản scan không có chữ, tài liệu dài bị cắt. */
function DocumentTextNote({ meta }: { meta: TextMeta | undefined }) {
  const { t } = useTranslation();
  if (!meta) return null;
  if (meta.chars === 0) return <div data-testid="document-no-text" className="text-xs text-[var(--amber)]">{t('files.noText')}</div>;
  if (meta.truncated) return <div className="text-xs text-[var(--amber)]">{t('files.textTruncated')}</div>;
  return null;
}

export function ComposerAttachmentChips({
  items, onRemove,
}: { items: ComposerAttachment[]; onRemove: (localId: string) => void }) {
  const { t } = useTranslation();
  const errorText = useUploadErrorText();
  const pagesText = usePagesText();
  if (!items.length) return null;
  return (
    <ul aria-label={t('files.composerList')} className="mx-auto mb-2 flex w-full max-w-3xl flex-wrap gap-2">
      {items.map((item) => (
        <li key={item.localId}
          data-testid="attachment-chip"
          className={`flex max-w-[18rem] items-center gap-2 rounded-lg border px-2.5 py-1.5 text-xs ${
            item.status === 'error' ? 'border-[var(--red)]/40 text-[var(--red)]' : 'border-[var(--border)] bg-[var(--background)]'
          }`}>
          <div className="min-w-0 flex-1">
            <div className="truncate font-medium" title={item.name}>{item.name}</div>
            {item.status === 'uploading' && item.progress >= 1 && isDocumentUpload(item.name) ? (
              // Byte đã gửi xong; máy chủ đang rút chữ (Spec 169) — vài giây với tài liệu dài.
              <div role="status" className="text-xs text-[var(--muted-foreground)]">{t('files.readingText', { name: item.name })}</div>
            ) : item.status === 'uploading' && (
              <div className="mt-1 h-1 w-full overflow-hidden rounded bg-[var(--secondary)]" role="progressbar"
                aria-label={t('files.uploading', { name: item.name })}
                aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(item.progress * 100)}>
                <div className="h-full bg-[var(--info)]" style={{ width: `${Math.round(item.progress * 100)}%` }} />
              </div>
            )}
            {item.status === 'ready' && (
              <>
                <div className="text-xs text-[var(--muted-foreground)]">
                  {[formatBytes(item.size), pagesText(item.textMeta)].filter(Boolean).join(' · ')}
                </div>
                <DocumentTextNote meta={item.textMeta} />
              </>
            )}
            {item.status === 'error' && <div role="alert" className="text-xs">{errorText(item.error, item.name)}</div>}
          </div>
          <button type="button" className="flex-none rounded p-0.5 hover:bg-[var(--secondary)]"
            aria-label={t('files.remove', { name: item.name })} onClick={() => onRemove(item.localId)}>
            <MorphIcon icon={X} size={12} />
          </button>
        </li>
      ))}
    </ul>
  );
}

function saveBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = name;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function ImageThumbnail({ attachment, devUser }: { attachment: MessageAttachment; devUser: string }) {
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
  if (!url) {
    return (
      <span className="flex h-20 w-28 items-center justify-center rounded-lg border border-[var(--border)] text-xs text-[var(--muted-foreground)]">
        {failed ? t('files.previewFailed') : attachment.name}
      </span>
    );
  }
  return <img src={url} alt={attachment.name} className="h-20 max-w-[10rem] rounded-lg border border-[var(--border)] object-cover" />;
}

/** File đính kèm của một tin nhắn: ảnh hiện thumbnail, file khác bấm để tải về; file đã xóa ghi "file đã xóa".
 * `downloadCard` (Spec 063 §3, C3): thẻ "📄 tên · cỡ · Tải xuống" dưới câu trả lời cuối của agent (file agent đã lưu);
 * file HTML agent lưu (≤ 2 MB) hiện inline bằng `HtmlPreview` (Spec 067 §1), vượt trần/tải lỗi → thẻ như cũ.
 * `onCardAction`: nút giao việc (`data-cai-action`) trong artifact của agent (Spec 068 §7.5). */
export function MessageAttachments({
  attachments, devUser, align = 'start', downloadCard = false, onCardAction,
}: {
  attachments?: MessageAttachment[] | null; devUser: string; align?: 'start' | 'end'; downloadCard?: boolean;
  /** Nút `data-cai-action` trong artifact (Spec 068 §7.5): giao việc cho agent đã dựng thẻ, trong hội thoại này. */
  onCardAction?: (prompt: string) => void;
}) {
  const { t } = useTranslation();
  const [error, setError] = useState<string | null>(null);
  const [previewing, setPreviewing] = useState<MessageAttachment | null>(null);
  if (!attachments?.length) return null;
  const download = async (item: MessageAttachment) => {
    setError(null);
    try {
      saveBlob(await fetchFileContent(item.file_id, { devUser }), item.name);
    } catch (cause) {
      setError(isApiError(cause) && cause.code === 'file_deleted' ? t('files.deleted') : t('files.downloadFailed'));
    }
  };
  const card = (item: MessageAttachment) => (downloadCard ? (
    // Spec 140 §8b (CV-12): thẻ file agent tạo — bấm tên để xem trước, "Tải xuống" để tải về.
    <span className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] bg-[var(--card)] px-2.5 py-1.5 text-xs text-[var(--foreground)] hover:border-[var(--muted-foreground)]">
      <button type="button" onClick={() => setPreviewing(item)} aria-label={t('files.previewOpen', { name: item.name })}
        className="inline-flex min-w-0 items-center gap-1.5 text-left">
        <MorphIcon icon={kindIcon(item.kind)} size={14} className="text-[var(--muted-foreground)]" />
        <span className="max-w-[14rem] truncate">{item.name}</span>
        <span className="text-xs text-[var(--muted-foreground)]">{formatBytes(item.size_bytes)}</span>
        <span data-testid="preview-card-action" className="link text-xs font-medium">· {t('files.previewAction')}</span>
      </button>
      <button type="button" onClick={() => void download(item)} aria-label={t('files.download', { name: item.name })}
        data-testid="download-card-action" className="link text-xs font-medium">
        · {t('files.downloadAction')}
      </button>
    </span>
  ) : (
    <button type="button" onClick={() => void download(item)}
      aria-label={t('files.download', { name: item.name })}
      className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] bg-[var(--card)] px-2.5 py-1.5 text-xs text-[var(--foreground)] hover:border-[var(--muted-foreground)]">
      <MorphIcon icon={kindIcon(item.kind)} size={14} className="text-[var(--muted-foreground)]" />
      <span className="max-w-[14rem] truncate">{item.name}</span>
      <span className="text-xs text-[var(--muted-foreground)]">{formatBytes(item.size_bytes)}</span>
    </button>
  ));
  // Artifact (tool artifact_render) hiện ở mọi chỗ có file đính kèm; HTML khác chỉ xem trước dưới câu trả lời cuối.
  const preview = (item: MessageAttachment) => isArtifactAttachment(item) || (downloadCard && isHtmlPreviewable(item));
  return (
    <div className={`mt-2 flex flex-col gap-1 ${align === 'end' ? 'items-end' : 'items-start'}`}>
      <ul aria-label={t('files.messageList')}
        className={`flex flex-wrap gap-2 ${attachments.some(preview) ? 'self-stretch' : ''}`}>
        {attachments.map((item) => (
          <li key={item.file_id} data-testid="message-attachment" className={preview(item) ? 'w-full' : undefined}>
            {item.deleted ? (
              <span className="inline-flex items-center gap-1.5 rounded-lg border border-dashed border-[var(--border)] px-2.5 py-1.5 text-xs text-[var(--muted-foreground)]">
                <MorphIcon icon={kindIcon(item.kind)} size={14} />
                <span className="line-through">{item.name}</span>
                <span>· {t('files.deleted')}</span>
              </span>
            ) : isArtifactAttachment(item) ? (
              <ArtifactAttachment attachment={item} devUser={devUser} fallback={card(item)} onAction={onCardAction} />
            ) : preview(item) ? (
              <HtmlPreview attachment={item} devUser={devUser} sizeLabel={formatBytes(item.size_bytes)}
                onDownload={() => void download(item)} fallback={card(item)} />
            ) : item.kind === 'image' && downloadCard ? (
              // Ảnh agent tạo: thumbnail mở xem trước (lối tắt cho chuột; bàn phím và trình đọc màn hình dùng thẻ bên dưới,
              // nên thumbnail không vào thứ tự Tab và không lặp tên nút), thẻ bên dưới để xem trước hoặc tải về.
              <span className="flex flex-col items-start gap-1">
                <button type="button" tabIndex={-1} aria-hidden="true" onClick={() => setPreviewing(item)}>
                  <ImageThumbnail attachment={item} devUser={devUser} />
                </button>
                {card(item)}
              </span>
            ) : item.kind === 'image' ? (
              <button type="button" onClick={() => void download(item)} aria-label={t('files.download', { name: item.name })}>
                <ImageThumbnail attachment={item} devUser={devUser} />
              </button>
            ) : card(item)}
          </li>
        ))}
      </ul>
      {error && <span role="alert" className="text-xs text-[var(--red)]">{error}</span>}
      {previewing && (
        <FilePreviewDialog attachment={previewing} devUser={devUser} onClose={() => setPreviewing(null)}
          onDownload={() => void download(previewing)} />
      )}
    </div>
  );
}

/** Panel nhỏ: file chưa xóa của hội thoại, để đính kèm lại (và xóa file mình tải lên). */
export function ConversationFilesPanel({
  conversationId, devUser, attachedIds, onAttach, onClose,
}: {
  conversationId: string;
  devUser: string;
  attachedIds: string[];
  onAttach: (file: ConversationFileView) => void;
  onClose: () => void;
}) {
  const { t, i18n } = useTranslation();
  const refDisplay = useRefDisplay();
  const pagesText = usePagesText();
  const [files, setFiles] = useState<ConversationFileView[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  const panelRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    listConversationFiles(conversationId, { devUser, signal: controller.signal })
      .then((page) => { setFiles(page.items); setError(null); })
      .catch((cause) => { if (!controller.signal.aborted && !(cause instanceof DOMException)) setError(t('files.loadFailed')); });
    return () => controller.abort();
  }, [conversationId, devUser, reload, t]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose(); };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  const remove = async (file: ConversationFileView) => {
    setError(null);
    try {
      await deleteConversationFile(file.file_id, { devUser });
      setReload((value) => value + 1);
    } catch {
      setError(t('files.deleteFailed', { name: file.name }));
    }
  };

  return (
    <div ref={panelRef} role="dialog" aria-label={t('files.panelTitle')}
      className="absolute bottom-10 left-0 z-20 w-80 rounded-xl border border-[var(--border)] bg-[var(--card)] p-3 shadow-lg">
      <div className="mb-2 flex items-center justify-between">
        <h3 className="text-sm font-bold text-[var(--foreground)]">{t('files.panelTitle')}</h3>
        <button type="button" aria-label={t('files.closePanel')} onClick={onClose} className="rounded p-0.5 hover:bg-[var(--secondary)]">
          <MorphIcon icon={X} size={14} />
        </button>
      </div>
      {error && <div role="alert" className="mb-2 text-xs text-[var(--red)]">{error}</div>}
      {files === null && !error && <LoadingRegion loading label={t('files.loading')}
        skeleton={<SkeletonList rows={3} lines={2} rowClassName="px-2 py-1.5" />} />}
      {files?.length === 0 && <div className="text-xs text-[var(--muted-foreground)]">{t('files.empty')}</div>}
      <ul className="max-h-64 space-y-1 overflow-y-auto">
        {files?.map((file) => {
          const attached = attachedIds.includes(file.file_id);
          return (
            <li key={file.file_id} className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-xs hover:bg-[var(--secondary)]">
              <MorphIcon icon={kindIcon(file.kind)} size={14} className="flex-none text-[var(--muted-foreground)]" />
              <div className="min-w-0 flex-1">
                <div className="truncate font-medium text-[var(--foreground)]" title={file.name}>{file.name}</div>
                {/* Spec 031 §1 (Q18): gốc của file — người tải lên hay agent lưu, và lúc nào. */}
                <div data-testid="file-origin" className="truncate text-xs text-[var(--muted-foreground)]">
                  {file.origin === 'agent' && file.agent_id
                    ? t('files.originAgent', { agent: refDisplay(file.agent_id).label, time: formatDateTime(file.created_at, i18n.language) })
                    : t('files.originUser', { person: refDisplay(file.uploader_ref).label, time: formatDateTime(file.created_at, i18n.language) })}
                </div>
                <div className="text-xs text-[var(--muted-foreground)]">
                  {formatBytes(file.size_bytes)}
                  {file.table_meta ? ` · ${t('files.shape', { rows: file.table_meta.row_count, columns: file.table_meta.column_count })}` : ''}
                  {file.text_meta?.pages ? ` · ${pagesText(file.text_meta)}` : ''}
                </div>
                <DocumentTextNote meta={file.text_meta} />
              </div>
              <button type="button" className="btn ghost !h-6 text-xs" disabled={attached}
                onClick={() => onAttach(file)} aria-label={t('files.reattach', { name: file.name })}>
                {attached ? t('files.attached') : t('files.attachAgain')}
              </button>
              {file.uploader_ref === devUser && (
                <button type="button" className="rounded p-1 text-[var(--muted-foreground)] hover:text-[var(--red)]"
                  aria-label={t('files.delete', { name: file.name })} onClick={() => void remove(file)}>
                  <MorphIcon icon={Trash2} size={13} />
                </button>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** Kéo thả file vào vùng soạn tin. */
export function useFileDrop(onFiles: (files: File[]) => void, enabled: boolean) {
  const [dragging, setDragging] = useState(false);
  const depth = useRef(0);
  const hasFiles = (event: React.DragEvent) => Array.from(event.dataTransfer?.types ?? []).includes('Files');
  return {
    dragging,
    handlers: {
      onDragEnter: (event: React.DragEvent) => {
        if (!enabled || !hasFiles(event)) return;
        event.preventDefault();
        depth.current += 1;
        setDragging(true);
      },
      onDragOver: (event: React.DragEvent) => {
        if (!enabled || !hasFiles(event)) return;
        event.preventDefault();
      },
      onDragLeave: () => {
        depth.current = Math.max(0, depth.current - 1);
        if (depth.current === 0) setDragging(false);
      },
      onDrop: (event: React.DragEvent) => {
        if (!enabled) return;
        event.preventDefault();
        depth.current = 0;
        setDragging(false);
        const files = Array.from(event.dataTransfer?.files ?? []);
        if (files.length) onFiles(files);
      },
    },
  };
}
