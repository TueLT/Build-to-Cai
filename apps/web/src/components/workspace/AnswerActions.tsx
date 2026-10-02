import React from 'react';
import { useTranslation } from 'react-i18next';
import { Check, Copy, Download } from 'lucide';
import { MorphIcon } from '../common/MorphIcon';

const BUTTON = 'grid h-7 w-7 place-items-center rounded-md text-[var(--muted-foreground)] transition-colors hover:bg-[var(--secondary)] hover:text-[var(--foreground)]';

/** Hàng nút dưới câu trả lời của agent: chép nguyên văn markdown, tải về dạng `.md`. */
export function AnswerActions({ text, fileName }: { text: string; fileName: string }) {
  const { t } = useTranslation();
  const [copied, setCopied] = React.useState(false);
  React.useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 1500);
    return () => window.clearTimeout(timer);
  }, [copied]);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    } catch {
      // Trình duyệt chặn clipboard: bỏ qua, người dùng vẫn bôi đen để chép được.
    }
  };
  const download = () => {
    const url = URL.createObjectURL(new Blob([text], { type: 'text/markdown;charset=utf-8' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = fileName;
    link.click();
    URL.revokeObjectURL(url);
  };

  const copyLabel = copied ? t('conversation.answerCopied') : t('conversation.copyAnswer');
  return (
    <div className="-ml-1.5 flex items-center gap-0.5" data-testid="answer-actions">
      <button type="button" className={BUTTON} onClick={() => void copy()} aria-label={copyLabel} title={copyLabel}>
        <MorphIcon icon={copied ? Check : Copy} size={14} />
      </button>
      <button type="button" className={BUTTON} onClick={download}
        aria-label={t('conversation.downloadAnswer')} title={t('conversation.downloadAnswer')}>
        <MorphIcon icon={Download} size={14} />
      </button>
    </div>
  );
}
