import React from 'react';
import { useTranslation } from 'react-i18next';

/**
 * "A đang nhập…" kèm ba chấm nhảy (Spec 060), đặt ngay trên ô soạn của phòng. `names` là tên hiển thị của người khác đang
 * nhập; rỗng thì không render. Vùng `aria-live="polite"` để trình đọc màn hình báo mà không ngắt việc đang đọc.
 * Người dùng tắt chuyển động (prefers-reduced-motion) thì chấm đứng yên.
 */
export function TypingIndicator({ names }: { names: string[] }) {
  const { t } = useTranslation();
  const label = names.length === 0 ? '' : names.length === 1 ? t('chat.typingOne', { name: names[0] })
    : names.length === 2 ? t('chat.typingTwo', { first: names[0], second: names[1] })
      : t('chat.typingMany', { name: names[0], count: names.length - 1 });
  return (
    <div aria-live="polite" className="min-h-5">
      {names.length > 0 && (
        <p data-testid="typing-indicator" className="flex items-center gap-2 pb-1 text-xs text-[var(--muted-foreground)]">
          <span aria-hidden="true" className="typing-dots"><span /><span /><span /></span>
          <span className="truncate">{label}</span>
        </p>
      )}
    </div>
  );
}
