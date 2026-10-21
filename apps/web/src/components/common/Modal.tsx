import React, { useCallback, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide';
import { useTranslation } from 'react-i18next';
import { MorphIcon } from './MorphIcon';
import { usePresence } from '../../lib/motion';
import { useDialogFocus } from './useDialogFocus';

export interface ModalProps {
  isOpen: boolean;
  onClose: () => void;
  title?: React.ReactNode;
  description?: React.ReactNode;
  children: React.ReactNode;
  footer?: React.ReactNode;
  size?: 'sm' | 'md' | 'lg' | 'xl' | 'full';
  closeOnBackdropClick?: boolean;
  closeOnEsc?: boolean;
  showCloseButton?: boolean;
  className?: string;
  backdropClassName?: string;
  id?: string;
}

export const Modal: React.FC<ModalProps> = ({
  isOpen,
  onClose,
  title,
  description,
  children,
  footer,
  size = 'lg',
  closeOnBackdropClick = true,
  closeOnEsc = true,
  showCloseButton = true,
  className = '',
  backdropClassName = '',
  id: customId,
}) => {
  const { t } = useTranslation();
  const reactId = useId();
  const modalId = customId || `cai-modal-${reactId}`;
  const titleId = `${modalId}-title`;
  const descId = `${modalId}-desc`;
  const contentRef = useRef<HTMLDivElement>(null);
  // Focus vào khung khi mở, Esc đóng, Tab đi vòng trong khung, khóa cuộn trang, trả focus khi đóng.
  useDialogFocus(contentRef, { active: isOpen, onEscape: closeOnEsc ? onClose : undefined });
  // WCAG 2.1.1 (axe `scrollable-region-focusable`): thân dài hơn khung thì nhận focus để bàn phím cuộn được, kể cả khi
  // trong thân không có gì bấm được (vd. danh sách phím tắt trên màn thấp). Thân vừa khung thì không thêm điểm dừng Tab.
  const [bodyScrolls, setBodyScrolls] = useState(false);
  const bodyRef = useCallback((node: HTMLDivElement | null) => {
    if (!node || typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(() => {
      setBodyScrolls(node.scrollHeight > node.clientHeight + 1);
      for (const child of Array.from(node.children)) observer.observe(child);
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  // Đóng: giữ thêm một chút để mờ đi (không biến mất tức thì); trong lúc đó không nhận tương tác.
  const presence = usePresence(isOpen);
  if (!presence.mounted) return null;
  const closing = presence.closing;

  const sizeClasses = {
    sm: 'max-w-sm',
    md: 'max-w-md',
    lg: 'max-w-lg',
    xl: 'max-w-xl',
    full: 'max-w-4xl',
  }[size];

  const handleBackdropClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (closeOnBackdropClick && e.target === e.currentTarget) {
      onClose();
    }
  };

  const hasHeader = Boolean(title || showCloseButton);

  // Lớp phủ chỉ làm tối nhẹ, không blur: nội dung phía sau vẫn rõ nhưng lùi xuống. Khung tách khỏi nền
  // bằng viền + bóng; header/footer đứng yên, chỉ thân cuộn khi nội dung dài.
  const modalContent = (
    <div
      role={closing ? undefined : 'dialog'}
      aria-modal={closing ? undefined : 'true'}
      aria-hidden={closing || undefined}
      inert={closing || undefined}
      aria-labelledby={title ? titleId : undefined}
      aria-describedby={description ? descId : undefined}
      onClick={handleBackdropClick}
      className={`fixed inset-0 z-50 flex items-center justify-center bg-[var(--backdrop)] p-4 ${closing ? 'animate-overlayOut pointer-events-none' : 'animate-overlayIn'} ${backdropClassName}`}
    >
      <div
        ref={contentRef}
        tabIndex={-1}
        className={`flex w-full ${sizeClasses} max-h-[calc(100dvh-32px)] flex-col overflow-hidden rounded-[var(--radius-xl)] border border-[var(--border)] bg-[var(--background)] text-[var(--foreground)] shadow-[var(--shadow-dialog)] focus:outline-none ${closing ? 'animate-fadeOut' : 'animate-fadeIn'} ${className}`}
      >
        {/* Header */}
        {hasHeader && (
          <div className="flex flex-none items-start justify-between gap-4 px-6 pb-4 pt-5">
            <div className="min-w-0 flex-1">
              {title && (
                <h2 id={titleId} className="text-base font-semibold leading-snug text-[var(--foreground)]">
                  {title}
                </h2>
              )}
              {description && (
                <p id={descId} className="mt-1 text-sm leading-normal text-[var(--muted-foreground)]">
                  {description}
                </p>
              )}
            </div>

            {showCloseButton && (
              <button
                type="button"
                onClick={onClose}
                className="icon-button -mr-2 -mt-1 flex-none"
                aria-label={t('common.close')}
                title={t('common.closeEsc')}
              >
                <MorphIcon icon={X} size={16} />
              </button>
            )}
          </div>
        )}

        {/* Body */}
        <div
          ref={bodyRef}
          tabIndex={bodyScrolls ? 0 : undefined}
          role={bodyScrolls ? 'region' : undefined}
          aria-labelledby={bodyScrolls && title ? titleId : undefined}
          className={`min-h-0 flex-1 overflow-y-auto px-6 pb-6 text-sm text-[var(--foreground)] focus:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-[var(--ring)] ${hasHeader ? '' : 'pt-6'}`}
        >
          {children}
        </div>

        {/* Footer */}
        {footer && (
          <div className="flex flex-none items-center justify-end gap-2 border-t border-[var(--border)] px-6 py-3.5">
            {footer}
          </div>
        )}
      </div>
    </div>
  );

  if (typeof document !== 'undefined') {
    return createPortal(modalContent, document.body);
  }

  return modalContent;
};

// Export alias Popup for convenience
export const Popup = Modal;
