import React from 'react';
import { DictationButton, DictationPreview, insertAt, useDictation } from './Dictation';

/** Ô soạn tự cao theo nội dung tới mức này (px), quá thì cuộn trong ô. */
const MAX_HEIGHT_PX = 200;
/** Thời gian mỗi gợi ý placeholder hiện trước khi đổi sang gợi ý kế (ms). */
const HINT_INTERVAL_MS = 5000;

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
  /** Gợi ý phụ, luân phiên sau `placeholder` khi ô còn trống và chưa bị khoá; không truyền thì placeholder đứng yên. */
  placeholderHints?: string[];
  /** Spec 140 D14 (CV-4): nút micro đọc chính tả cạnh nút gửi và Ctrl/⌘+D; chỉ hiện khi trình duyệt hỗ trợ. */
  dictation?: boolean;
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
  placeholderHints,
  dictation: dictationEnabled = false,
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
    // Ô trống cao đúng một dòng (`rows={1}`, placeholder không xuống dòng): khỏi đo `scrollHeight`, vốn bắt trình duyệt
    // tính layout cả trang ngay lúc gắn vào (lúc mở hội thoại; Spec 140 D16).
    if (!element.value) {
      element.style.height = '';
      return;
    }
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

  // Placeholder luân phiên: [placeholder, ...hints]. Chỉ chạy khi ô trống và còn dùng được; có chữ/khoá thì về gợi ý đầu.
  const hintKey = placeholderHints?.join('\u0001') ?? '';
  const phrases = React.useMemo(
    () => (placeholder && placeholderHints?.length ? [placeholder, ...placeholderHints] : null),
    // hintKey đại diện cho nội dung mảng, tránh tính lại khi mảng đổi tham chiếu.
    [placeholder, hintKey],
  );
  const [hintIndex, setHintIndex] = React.useState(0);
  const rotating = !!phrases && value === '' && !disabled;
  React.useEffect(() => {
    if (!rotating || !phrases) { setHintIndex(0); return; }
    const timer = window.setInterval(() => setHintIndex((index) => (index + 1) % phrases.length), HINT_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [rotating, phrases]);
  const shownPlaceholder = rotating && phrases ? phrases[hintIndex % phrases.length] : placeholder;
  // Đổi gợi ý thì chữ mới trượt lên và hiện dần (Web Animations trên ::placeholder; jsdom/trình duyệt cũ không có thì bỏ qua).
  React.useEffect(() => {
    const element = ownRef.current;
    if (hintIndex === 0 || !element || typeof element.animate !== 'function') return;
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
    try {
      element.animate(
        [{ opacity: 0, transform: 'translateY(4px)' }, { opacity: 1, transform: 'none' }],
        { duration: 240, easing: 'ease-out', pseudoElement: '::placeholder' },
      );
    } catch { /* trình duyệt chưa hỗ trợ animate pseudo-element: đổi chữ không hiệu ứng */ }
  }, [hintIndex]);

  // Câu đọc chính tả đã chốt chèn vào vị trí con trỏ khi ô nhập đang focus (nút micro không lấy focus), không thì nối vào
  // cuối; đọc chữ từ ô nhập (luôn mới nhất), con trỏ đứng sau chữ vừa chèn.
  const dictation = useDictation((text) => {
    const element = ownRef.current;
    const current = element?.value ?? value;
    const focused = !!element && element.ownerDocument.activeElement === element;
    const next = insertAt(current, focused ? element.selectionStart : current.length,
      focused ? element.selectionEnd : current.length, text);
    onChange(next.value);
    requestAnimationFrame(() => { element?.focus(); element?.setSelectionRange(next.caret, next.caret); });
  });
  const canDictate = dictationEnabled && dictation.supported;

  const handleKeyDown =(event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    // Ctrl/⌘+D: bật/tắt đọc chính tả (như Grok Bot); chặn luôn phím đánh dấu trang của trình duyệt khi ô nhập đang focus.
    if (canDictate && (event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === 'd') {
      event.preventDefault();
      dictation.toggle();
      return;
    }
    onKeyDown?.(event);
    if (event.defaultPrevented || event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    event.currentTarget.form?.requestSubmit();
  };

  return (
    <form onSubmit={(event) => { dictation.cancel(); onSubmit(event); }} className={`relative ${className}`}>
      {popover}
      <div className="flex w-full flex-col rounded-2xl border border-[var(--border)] bg-[var(--background)] shadow-xs">
        {header}
        {canDictate && <DictationPreview dictation={dictation} />}
        {/* Điện thoại: ô nhập chiếm cả dòng trên, công cụ và nút gửi ở dòng dưới (một dòng thì ô nhập chỉ còn vài chữ). */}
        <div className={`flex w-full items-end max-sm:flex-wrap ${compact ? 'gap-1.5 p-1.5' : 'gap-2 py-2 pl-2 pr-2.5'}`}>
          {leading}
          <textarea
            {...inputProps}
            ref={setRefs}
            id={id}
            // Spec 140 D5: phím `/` focus ô nhập đang hiện (lib/hotkeys.ts).
            data-composer=""
            rows={1}
            value={value}
            onChange={(event) => onChange(event.target.value)}
            onKeyDown={handleKeyDown}
            aria-label={ariaLabel}
            placeholder={shownPlaceholder}
            disabled={disabled}
            autoFocus={autoFocus}
            className={`min-w-0 flex-1 resize-none border-0 max-sm:order-first max-sm:basis-full max-sm:px-1.5 bg-transparent text-[var(--foreground)] outline-none placeholder:truncate placeholder:text-[var(--muted-foreground)] disabled:cursor-not-allowed disabled:opacity-60 ${
              compact ? 'py-1 text-xs leading-5' : 'py-1.5 text-sm leading-6'
            }`}
          />
          {(trailing || canDictate) && (
            <div className={`flex flex-none items-end max-sm:ml-auto ${compact ? 'gap-1.5' : 'gap-2'}`}>
              {canDictate && <DictationButton dictation={dictation} disabled={disabled} />}
              {trailing}
            </div>
          )}
        </div>
      </div>
    </form>
  );
};
