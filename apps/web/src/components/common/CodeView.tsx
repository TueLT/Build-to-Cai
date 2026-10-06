import { useTranslation } from 'react-i18next';
import { Markdown } from './Markdown';

/** Rào markdown dài hơn mọi chuỗi backtick trong code, để code chứa ``` vẫn nằm trọn trong một khối. */
function fenced(code: string, language: string): string {
  const longest = Math.max(0, ...(code.match(/`+/g) ?? []).map((run) => run.length));
  const fence = '`'.repeat(Math.max(3, longest + 1));
  return `${fence}${language}\n${code.replace(/\n+$/, '')}\n${fence}`;
}

/** Khối code giống khối code trong tin nhắn (`Markdown`): tên ngôn ngữ, nút sao chép, tô màu cú pháp, cuộn ngang. */
export function CodeView({ code, language = '' }: { code: string; language?: string }) {
  return <Markdown>{fenced(code, language)}</Markdown>;
}

/**
 * Output của lần chạy code hoặc kết quả thô: khối chữ mono đơn giản, giữ nguyên khoảng trắng để bảng (vd DataFrame) thẳng
 * cột; dài thì cuộn trong khối. `wrap`: văn bản một dòng rất dài (không có cột để giữ) thì xuống dòng thay vì cuộn ngang.
 */
export function CodeOutput({ text, wrap = false }: { text: string; wrap?: boolean }) {
  const { t } = useTranslation();
  return (
    <div className="overflow-hidden rounded-xl border border-[var(--border)]" data-testid="code-output">
      <div className="border-b border-[var(--border)] bg-[var(--secondary)] px-4 py-1 text-xs text-[var(--muted-foreground)]">
        {t('sandbox.output')}
      </div>
      <pre className={`mono max-h-72 overflow-auto px-4 py-3 text-xs leading-5 text-[var(--foreground)] ${
        wrap ? 'whitespace-pre-wrap [overflow-wrap:anywhere]' : 'whitespace-pre'}`}>{text}</pre>
    </div>
  );
}
