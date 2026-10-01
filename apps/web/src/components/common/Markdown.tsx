import React from 'react';
import ReactMarkdown, { type Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';

/**
 * Hiển thị chữ do agent viết (tin nhắn, summary phiếu duyệt, nội dung bàn giao) dạng markdown: tiêu đề, danh sách,
 * **đậm**, `code`, bảng (GFM). Nội dung agent là dữ liệu không tin cậy (có thể bị prompt injection), nên:
 * - không render HTML thô (`skipHtml`), không tải ảnh (ảnh nhúng có thể lén gửi dữ liệu ra URL ngoài): ảnh hiện thành chữ;
 * - link mở tab mới với `rel="noopener noreferrer"`; URL nguy hiểm (`javascript:`…) bị react-markdown loại sẵn.
 * Văn bản thường (không có cú pháp markdown) vẫn hiện như cũ: xuống dòng đơn được giữ bằng `whitespace-pre-line`.
 */
const components: Components = {
  h1: ({ children }) => <h3 className="mt-4 mb-1.5 text-[15px] font-semibold first:mt-0">{children}</h3>,
  h2: ({ children }) => <h3 className="mt-4 mb-1.5 text-[15px] font-semibold first:mt-0">{children}</h3>,
  h3: ({ children }) => <h4 className="mt-3.5 mb-1 text-sm font-semibold first:mt-0">{children}</h4>,
  h4: ({ children }) => <h5 className="mt-3 mb-1 font-semibold first:mt-0">{children}</h5>,
  h5: ({ children }) => <h6 className="mt-3 mb-1 font-semibold first:mt-0">{children}</h6>,
  h6: ({ children }) => <h6 className="mt-3 mb-1 font-semibold first:mt-0">{children}</h6>,
  p: ({ children }) => <p className="my-2 whitespace-pre-line first:mt-0 last:mb-0">{children}</p>,
  ul: ({ children }) => <ul className="my-2 list-disc space-y-1 pl-5 first:mt-0 last:mb-0">{children}</ul>,
  ol: ({ children }) => <ol className="my-2 list-decimal space-y-1 pl-5 first:mt-0 last:mb-0">{children}</ol>,
  li: ({ children }) => <li className="whitespace-pre-line pl-0.5">{children}</li>,
  strong: ({ children }) => <strong className="font-semibold text-[var(--foreground)]">{children}</strong>,
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noopener noreferrer" className="text-[var(--blue)] underline underline-offset-2 break-all">
      {children}
    </a>
  ),
  img: ({ alt, src }) => <span className="text-[var(--muted-foreground)]">[ảnh: {alt || src}]</span>,
  code: ({ className, children }) => className
    ? <code className={`mono ${className}`}>{children}</code>
    : <code className="mono rounded bg-[var(--secondary)] px-1 py-0.5 text-[0.9em]">{children}</code>,
  pre: ({ children }) => (
    <pre className="my-2 overflow-x-auto rounded-lg bg-[var(--secondary)] p-3 text-xs leading-5 first:mt-0 last:mb-0">{children}</pre>
  ),
  blockquote: ({ children }) => (
    <blockquote className="my-2 border-l-2 border-[var(--border)] pl-3 text-[var(--muted-foreground)]">{children}</blockquote>
  ),
  hr: () => <hr className="my-3 border-[var(--border)]" />,
  table: ({ children }) => (
    <div className="my-2 overflow-x-auto first:mt-0 last:mb-0">
      <table className="w-full border-collapse text-xs">{children}</table>
    </div>
  ),
  th: ({ children }) => <th className="border-b border-[var(--border)] px-2 py-1.5 text-left font-semibold">{children}</th>,
  td: ({ children }) => <td className="border-b border-[var(--border)] px-2 py-1.5 align-top">{children}</td>,
};

/** `trailing`: phần tử nối ngay sau chữ cuối (con trỏ khi stream); đoạn văn cuối thành inline để nó nằm cùng dòng. */
export function Markdown({ children, className = '', trailing }: {
  children: string; className?: string; trailing?: React.ReactNode;
}) {
  return (
    <div className={`min-w-0 break-words ${trailing ? '[&>p:nth-last-child(2)]:inline' : ''} ${className}`}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} skipHtml components={components}>
        {children}
      </ReactMarkdown>
      {trailing}
    </div>
  );
}
