import React, { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { Download, FileText, Maximize2, X } from 'lucide';
import { fetchFileContent, type MessageAttachment } from '../../api/client';
import { MorphIcon } from '../common/MorphIcon';

/**
 * Spec 067 §1: file HTML agent lưu (dashboard) hiện inline dưới câu trả lời cuối thay vì chỉ thẻ tải xuống.
 *
 * Quyết định PoC của Project Lead (Q1, 12/10/2026): iframe `srcdoc` **không có thuộc tính `sandbox`** — script của
 * dashboard chạy cùng origin với web cAI (đọc được trang cha, sessionStorage, gọi API dưới danh nghĩa người xem). Rủi ro
 * đã chấp nhận cho demo/PoC, ghi ở Spec 067 §1; chuyển sang iframe sandbox + CSP là TODO §6 — không dùng ở production.
 * Cùng origin nên web đọc được chiều cao trang (`contentDocument` + `ResizeObserver`) để khung co giãn theo nội dung.
 */

/** Trần hiển thị inline; lớn hơn → thẻ tải xuống như cũ. */
export const HTML_PREVIEW_MAX_BYTES = 2 * 1024 * 1024;
const MIN_HEIGHT = 240;
const MAX_HEIGHT = 900;

export function isHtmlPreviewable(item: MessageAttachment): boolean {
  return !item.deleted && item.mime_type === 'text/html' && item.size_bytes <= HTML_PREVIEW_MAX_BYTES;
}

function clampHeight(value: number): number {
  return Math.min(MAX_HEIGHT, Math.max(MIN_HEIGHT, Math.ceil(value)));
}

/** Khung tự co giãn: đo `documentElement.scrollHeight` khi tải xong và mỗi lần body đổi cỡ (trần 900 px, cuộn bên trong). */
function useAutoHeight() {
  const [height, setHeight] = useState(MIN_HEIGHT);
  const observer = useRef<ResizeObserver | null>(null);
  useEffect(() => () => observer.current?.disconnect(), []);
  const onLoad = useCallback((event: React.SyntheticEvent<HTMLIFrameElement>) => {
    const frame = event.currentTarget;
    const doc = frame.contentDocument;
    if (!doc?.documentElement) return;
    const measure = () => setHeight(clampHeight(doc.documentElement.scrollHeight));
    measure();
    observer.current?.disconnect();
    // ResizeObserver của chính cửa sổ iframe (gắn với document đó); môi trường không có thì chỉ đo một lần.
    const Observer = (frame.contentWindow as (Window & { ResizeObserver?: typeof ResizeObserver }) | null)?.ResizeObserver
      ?? (typeof ResizeObserver === 'function' ? ResizeObserver : undefined);
    if (Observer && doc.body) {
      observer.current = new Observer(measure);
      observer.current.observe(doc.body);
    }
  }, []);
  return { height, onLoad };
}

function ExpandedHtml({ name, html, onDownload, onClose }: {
  name: string; html: string; onDownload: () => void; onClose: () => void;
}) {
  const { t } = useTranslation();
  const closeRef = useRef<HTMLButtonElement>(null);
  const frameDoc = useRef<Document | null>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const onKeyDown = useRef((event: KeyboardEvent) => {
    if (event.key !== 'Escape') return;
    event.preventDefault();
    onCloseRef.current();
  }).current;
  useEffect(() => {
    closeRef.current?.focus();
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      frameDoc.current?.removeEventListener('keydown', onKeyDown);
    };
  }, [onKeyDown]);
  // Focus nằm trong iframe thì phím Esc đi vào document của iframe (cùng origin): nghe cả ở đó.
  const onFrameLoad = (event: React.SyntheticEvent<HTMLIFrameElement>) => {
    frameDoc.current?.removeEventListener('keydown', onKeyDown);
    frameDoc.current = event.currentTarget.contentDocument;
    frameDoc.current?.addEventListener('keydown', onKeyDown);
  };
  const dialog = (
    <div role="dialog" aria-modal="true" aria-label={t('files.htmlPreview.dialog', { name })}
      className="fixed inset-0 z-50 flex flex-col bg-[var(--background)]">
      <div className="flex flex-none items-center gap-2 border-b border-[var(--border)] px-4 py-2">
        <MorphIcon icon={FileText} size={14} className="flex-none text-[var(--muted-foreground)]" />
        <span className="min-w-0 flex-1 truncate text-sm font-medium text-[var(--foreground)]" title={name}>{name}</span>
        <button type="button" className="btn ghost !h-7 gap-1 text-xs" onClick={onDownload}
          aria-label={t('files.download', { name })}>
          <MorphIcon icon={Download} size={13} />{t('files.downloadAction')}
        </button>
        <button ref={closeRef} type="button" className="btn ghost !h-7 gap-1 text-xs" onClick={onClose}
          title={t('common.closeEsc')}>
          <MorphIcon icon={X} size={13} />{t('files.htmlPreview.close')}
        </button>
      </div>
      <iframe title={t('files.htmlPreview.frame', { name })} srcDoc={html} onLoad={onFrameLoad}
        className="min-h-0 w-full flex-1 border-0 bg-white" />
    </div>
  );
  return createPortal(dialog, document.body);
}

/** Khung xem trước HTML; tải lỗi → `fallback` (thẻ tải xuống như cũ). */
export function HtmlPreview({ attachment, devUser, sizeLabel, onDownload, fallback }: {
  attachment: MessageAttachment;
  devUser: string;
  sizeLabel: string;
  onDownload: () => void;
  fallback: React.ReactNode;
}) {
  const { t } = useTranslation();
  const [html, setHtml] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const { height, onLoad } = useAutoHeight();
  const collapse = useCallback(() => setExpanded(false), []);

  useEffect(() => {
    const controller = new AbortController();
    setHtml(null);
    setFailed(false);
    fetchFileContent(attachment.file_id, { devUser, signal: controller.signal })
      .then((blob) => blob.text())
      .then((text) => { if (!controller.signal.aborted) setHtml(text); })
      .catch((cause) => { if (!controller.signal.aborted && !(cause instanceof DOMException)) setFailed(true); });
    return () => controller.abort();
  }, [attachment.file_id, devUser]);

  if (failed) return <>{fallback}</>;
  const name = attachment.name;
  return (
    <div data-testid="html-preview"
      className="w-full overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--card)]">
      <div className="flex items-center gap-2 border-b border-[var(--border)] px-2.5 py-1.5 text-xs">
        <MorphIcon icon={FileText} size={14} className="flex-none text-[var(--muted-foreground)]" />
        <span className="min-w-0 max-w-[20rem] truncate font-medium text-[var(--foreground)]" title={name}>{name}</span>
        <span className="text-[var(--muted-foreground)]">{sizeLabel}</span>
        <span className="flex-1" />
        <button type="button" className="btn ghost !h-6 gap-1 text-xs" disabled={html === null}
          onClick={() => setExpanded(true)} aria-label={t('files.htmlPreview.expandLabel', { name })}>
          <MorphIcon icon={Maximize2} size={12} />{t('files.htmlPreview.expand')}
        </button>
        <button type="button" className="btn ghost !h-6 gap-1 text-xs" onClick={onDownload}
          aria-label={t('files.download', { name })}>
          <MorphIcon icon={Download} size={12} />{t('files.downloadAction')}
        </button>
      </div>
      {html === null ? (
        <div aria-busy="true" style={{ height: MIN_HEIGHT }}
          className="flex items-center justify-center text-xs text-[var(--muted-foreground)]">
          {t('files.htmlPreview.loading', { name })}
        </div>
      ) : (
        // Không có `sandbox`: quyết định PoC (Spec 067 §1), chuyển sang sandbox ở §6.
        <iframe title={t('files.htmlPreview.frame', { name })} srcDoc={html} onLoad={onLoad}
          style={{ height }} className="block w-full border-0 bg-white" />
      )}
      {expanded && html !== null && (
        <ExpandedHtml name={name} html={html} onDownload={onDownload} onClose={collapse} />
      )}
    </div>
  );
}
