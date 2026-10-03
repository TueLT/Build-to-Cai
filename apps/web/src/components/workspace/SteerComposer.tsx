import React, { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Send } from 'lucide';
import { MorphIcon } from '../common/MorphIcon';

/** Spec 055 §4: khung soạn nhỏ của "Điều hướng" — chỉ dẫn cho riêng một việc đang chạy. Enter gửi (Shift+Enter xuống
 * dòng), Esc đóng (không lan ra phím Esc tạm dừng của hội thoại). */
export function SteerComposer({ agentName, disabled = false, onSubmit, onCancel }: {
  agentName: string;
  disabled?: boolean;
  onSubmit: (text: string) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const [text, setText] = useState('');
  const inputRef = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { inputRef.current?.focus(); }, []);
  const value = text.trim();
  const submit = (event?: React.FormEvent) => {
    event?.preventDefault();
    if (!value || disabled) return;
    onSubmit(value);
    setText('');
  };
  return (
    <form onSubmit={submit} data-testid="steer-composer"
      className="flex items-end gap-2 rounded-xl border border-[var(--border)] bg-[var(--background)] p-2">
      <textarea
        ref={inputRef}
        rows={1}
        value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); onCancel(); return; }
          if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); submit(); }
        }}
        aria-label={t('steer.placeholder', { name: agentName })}
        placeholder={t('steer.placeholder', { name: agentName })}
        className="min-h-7 min-w-0 flex-1 resize-none bg-transparent px-1 text-sm leading-6 text-[var(--foreground)] outline-none placeholder:text-[var(--muted-foreground)]"
      />
      <button type="button" className="btn ghost !h-7 text-xs" onClick={onCancel}>{t('steer.cancel')}</button>
      <button type="submit" disabled={!value || disabled} aria-label={t('steer.send')} title={t('steer.send')}
        className="flex h-7 w-7 flex-none items-center justify-center rounded-full bg-[var(--foreground)] text-[var(--background)] transition hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-30">
        <MorphIcon icon={Send} size={13} />
      </button>
    </form>
  );
}
