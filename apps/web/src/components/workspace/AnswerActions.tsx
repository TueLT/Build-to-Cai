import React from 'react';
import { useTranslation } from 'react-i18next';
import { Check, Copy, Download } from 'lucide';
import { MorphIcon } from '../common/MorphIcon';

/** Nút chép nguyên văn markdown và tải về dạng `.md` của câu trả lời — nằm trong thanh thao tác hiện khi rê chuột/focus
 * vào hàng tin (phản hồi #10), không cố định dưới mỗi tin. */
export function AnswerActions({ text, fileName }: { text: string; fileName?: string }) {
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
    link.download = fileName ?? 'cai.md';
    link.click();
    URL.revokeObjectURL(url);
  };

  const copyLabel = copied ? t('conversation.answerCopied') : t('conversation.copyAnswer');
  return (
    <span className="contents" data-testid="answer-actions">
      <button type="button" className="msg-tool" onClick={() => void copy()} aria-label={copyLabel} title={copyLabel}>
        <MorphIcon icon={copied ? Check : Copy} size={13} />
        <span aria-hidden="true">{copied ? t('chat.copied') : t('chat.copy')}</span>
      </button>
      {fileName && (
        <button type="button" className="msg-tool" onClick={download}
          aria-label={t('conversation.downloadAnswer')} title={t('conversation.downloadAnswer')}>
          <MorphIcon icon={Download} size={13} />
          <span aria-hidden="true">{t('chat.download')}</span>
        </button>
      )}
    </span>
  );
}
