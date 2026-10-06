import React from 'react';

/** Ô soạn tự cao theo nội dung tới mức này (px), quá thì cuộn trong ô. */
const MAX_HEIGHT_PX = 200;

export interface ChatComposerProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: (event: React.FormEvent<HTMLFormElement>) => void;
  placeholder?: string;
  ariaLabel: string;
  disabled?: boolean;
  autoFocus?: boolean;
  leading?: React.ReactNode;
  trailing: React.ReactNode;
  className?: string;
  id?: string;
  /** Thanh chat thấp hơn, chữ nhỏ hơn (màn hội thoại). */
  compact?: boolean;
  /** Gọi trước xử lý Enter của ô soạn; `preventDefault()` thì ô soạn không gửi (menu "/" chọn skill). */
  onKeyDown?: (event: React.KeyboardEvent<HTMLTextAreaElement>) => void;
  /** Thuộc tính ARIA thêm cho ô nhập, ví dụ combobox của menu "/". */
  inputProps?: Omit<React.TextareaHTMLAttributes<HTMLTextAreaElement>, 'value' | 'onChange' | 'onKeyDown'>;
  /** Nội dung nổi ngay phía trên thanh chat (menu "/"). */
  popover?: React.ReactNode;
  /** Dòng nằm trong khung, phía trên ô nhập (ví dụ "Đang trả lời …"). */
  header?: React.ReactNode;
  /** Ref tới ô nhập, để nơi dùng focus sau khi điền sẵn nội dung. */
  inputRef?: React.Ref<HTMLTextAreaElement>;
}

/**
 * Khung soạn tin dùng chung: ô nhập nhiều dòng tự cao theo nội dung. Enter gửi, Shift+Enter xuống dòng; đang gõ bộ gõ
 * (IME, ví dụ Telex/VNI) thì Enter không gửi.
 */
export const ChatComposer: React.FC<ChatComposerProps> = ({
  value,
  onChange,
  onSubmit,
  placeholder,
  ariaLabel,
  disabled = false,
  autoFocus = false,
  leading,
  trailing,
  className = '',
  id,
  compact = false,
  onKeyDown,
  inputProps,
  popover,
  header,
  inputRef,
}) => {
  const ownRef = React.useRef<HTMLTextAreaElement | null>(null);
  const setRefs = React.useCallback((node: HTMLTextAreaElement | null) => {
    ownRef.current = node;
    if (typeof inputRef === 'function') inputRef(node);
    else if (inputRef) (inputRef as React.MutableRefObject<HTMLTextAreaElement | null>).current = node;
  }, [inputRef]);

  const fitHeight = React.useCallback(() => {
    const element = ownRef.current;
    if (!element) return;
    element.style.height = 'auto';
    element.style.height = `${Math.min(element.scrollHeight, MAX_HEIGHT_PX)}px`;
  }, []);
  React.useLayoutEffect(fitHeight, [value, fitHeight]);
  // Bề ngang ô nhập đổi (lúc gắn vào trang còn hẹp, đổi cỡ cửa sổ) thì đo lại, để chữ/placeholder không giữ chiều cao cũ.
  React.useEffect(() => {
    const element = ownRef.current;
    if (!element || typeof ResizeObserver === 'undefined') return;
    let width = element.clientWidth;
    const observer = new ResizeObserver(() => {
      if (element.clientWidth === width) return;
      width = element.clientWidth;
      fitHeight();
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [fitHeight]);

  const handleKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    onKeyDown?.(event);
    if (event.defaultPrevented || event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    event.currentTarget.form?.requestSubmit();
  };

  return (
    <form onSubmit={onSubmit} className={`relative ${className}`}>
      {popover}
      <div className="flex w-full flex-col rounded-2xl border border-[var(--border)] bg-[var(--background)] shadow-xs transition-[border-color,box-shadow] focus-within:border-[var(--ring)] focus-within:ring-2 focus-within:ring-[var(--ring)]/20">
        {header}
        <div className={`flex w-full items-end ${compact ? 'gap-1.5 p-1.5' : 'gap-2 py-2 pl-2 pr-2.5'}`}>
          {leading}
          <textarea
            {...inputProps}
            ref={setRefs}
            id={id}
            rows={1}
            value={value}
            onChange={(event) => onChange(event.target.value)}
            onKeyDown={handleKeyDown}
            aria-label={ariaLabel}
            placeholder={placeholder}
            disabled={disabled}
            autoFocus={autoFocus}
            className={`min-w-0 flex-1 resize-none border-0 bg-transparent text-[var(--foreground)] outline-none placeholder:truncate placeholder:text-[var(--muted-foreground)] disabled:cursor-not-allowed disabled:opacity-60 ${
              compact ? 'py-1 text-[13px] leading-5' : 'py-1.5 text-sm leading-6'
            }`}
          />
          {trailing}
        </div>
      </div>
    </form>
  );
};
