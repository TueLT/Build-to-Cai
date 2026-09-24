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
}) => {
  return (
    <form onSubmit={onSubmit} className={className}>
      <div className="flex w-full items-center gap-2 rounded-full border border-[var(--border)] bg-[var(--background)] py-2 pl-2 pr-2.5 shadow-xs transition-colors focus-within:border-[var(--foreground)]/25">
        {leading}
        <input
          id={id}
          type="text"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          aria-label={ariaLabel}
          placeholder={placeholder}
          disabled={disabled}
          autoFocus={autoFocus}
          className="min-w-0 flex-1 border-0 bg-transparent py-1.5 text-sm text-[var(--foreground)] outline-none placeholder:text-[var(--muted-foreground)] disabled:cursor-not-allowed disabled:opacity-60"
        />
        {trailing}
      </div>
    </form>
  );
};
