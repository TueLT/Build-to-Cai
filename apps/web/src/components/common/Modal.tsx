import React, { useEffect, useRef, useId } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide';
import { MorphIcon } from './MorphIcon';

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
  const reactId = useId();
  const modalId = customId || `cai-modal-${reactId}`;
  const titleId = `${modalId}-title`;
  const descId = `${modalId}-desc`;
  const contentRef = useRef<HTMLDivElement>(null);
  const previousActiveElement = useRef<HTMLElement | null>(null);

  // Focus management and body scroll lock
  useEffect(() => {
    if (!isOpen) return;

    previousActiveElement.current = document.activeElement as HTMLElement;

    // Lock scroll on body
    const originalOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';

    // Focus content or first input
    contentRef.current?.focus();

    return () => {
      document.body.style.overflow = originalOverflow;
      previousActiveElement.current?.focus();
    };
  }, [isOpen]);

  // Handle ESC key
  useEffect(() => {
    if (!isOpen || !closeOnEsc) return;

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, closeOnEsc, onClose]);

  if (!isOpen) return null;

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

  const modalContent = (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby={title ? titleId : undefined}
      aria-describedby={description ? descId : undefined}
      onClick={handleBackdropClick}
      className={`fixed inset-0 z-50 flex items-center justify-center bg-[var(--backdrop)] backdrop-blur-sm p-4 overflow-y-auto animate-fadeIn ${backdropClassName}`}
    >
      <div
        ref={contentRef}
        tabIndex={-1}
        className={`bg-[var(--background)] text-[var(--foreground)] rounded-[var(--radius-xl)] shadow-[var(--shadow)] w-full ${sizeClasses} p-[var(--s6)] overflow-y-auto focus:outline-none max-h-[calc(100dvh-48px)] transition-all duration-150 ${className}`}
      >
        {/* Header */}
        {(title || showCloseButton) && (
          <div className="flex items-center justify-between gap-4 mb-[var(--s5)]">
            <div className="min-w-0 flex-1">
              {title && (
                <h2 id={titleId} className="text-[length:var(--text-lg)] font-semibold text-[var(--foreground)] leading-tight">
                  {title}
                </h2>
              )}
              {description && (
                <p id={descId} className="text-[length:var(--text-sm)] text-[var(--muted-foreground)] mt-1 leading-normal">
                  {description}
                </p>
              )}
            </div>

            {showCloseButton && (
              <button
                type="button"
                onClick={onClose}
                className="icon-button flex-none -mr-1 -mt-1"
                aria-label="Đóng"
                title="Đóng (Esc)"
              >
                <MorphIcon icon={X} size={16} />
              </button>
            )}
          </div>
        )}

        {/* Body */}
        <div className="text-xs text-[var(--foreground)]">
          {children}
        </div>

        {/* Footer */}
        {footer && (
          <div className="flex items-center justify-end gap-2 mt-[var(--s6)]">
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
