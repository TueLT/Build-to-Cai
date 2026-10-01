import React from 'react';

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
  onKeyDown?: (event: React.KeyboardEvent<HTMLInputElement>) => void;
  /** Thuộc tính ARIA thêm cho input, ví dụ combobox của menu "/". */
  inputProps?: Omit<React.InputHTMLAttributes<HTMLInputElement>, 'value' | 'onChange' | 'onKeyDown'>;
  /** Nội dung nổi ngay phía trên thanh chat (menu "/"). */
  popover?: React.ReactNode;
  /** Ref tới ô nhập, để nơi dùng focus sau khi điền sẵn nội dung. */
  inputRef?: React.Ref<HTMLInputElement>;
}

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
  inputRef,
}) => {
  return (
    <form onSubmit={onSubmit} className={`relative ${className}`}>
      {popover}
      <div
        className={`flex w-full items-center rounded-full border border-[var(--border)] bg-[var(--background)] shadow-xs transition-colors focus-within:border-[var(--foreground)]/25 ${
          compact ? 'gap-1.5 py-1 pl-1.5 pr-1.5' : 'gap-2 py-2 pl-2 pr-2.5'
        }`}
      >
        {leading}
        <input
          {...inputProps}
          ref={inputRef}
          id={id}
          type="text"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={onKeyDown}
          aria-label={ariaLabel}
          placeholder={placeholder}
          disabled={disabled}
          autoFocus={autoFocus}
          className={`min-w-0 flex-1 border-0 bg-transparent text-[var(--foreground)] outline-none placeholder:text-[var(--muted-foreground)] disabled:cursor-not-allowed disabled:opacity-60 ${
            compact ? 'py-1 text-[13px]' : 'py-1.5 text-sm'
          }`}
        />
        {trailing}
      </div>
    </form>
  );
};
