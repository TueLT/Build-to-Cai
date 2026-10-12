import React from 'react';
import { useTranslation } from 'react-i18next';
import i18n from '../../i18n';
import ReactMarkdown, { type Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Check, Copy } from 'lucide';
import { MorphIcon } from './MorphIcon';
import { highlighterVersion, rehypeCodeHighlight, subscribeHighlighter } from './rehypeCodeHighlight';
import { splitMentions, type MentionToken } from './mentionTokens';

/**
 * Hiển thị chữ do agent viết (tin nhắn, summary phiếu duyệt, nội dung bàn giao) dạng markdown: tiêu đề, danh sách,
 * **đậm**, `code`, bảng (GFM), khối code có tô màu cú pháp. Nội dung agent là dữ liệu không tin cậy (có thể bị prompt
 * injection), nên:
 * - không render HTML thô (`skipHtml`), không tải ảnh (ảnh nhúng có thể lén gửi dữ liệu ra URL ngoài): ảnh hiện thành chữ;
 * - link mở tab mới với `rel="noopener noreferrer"`; URL nguy hiểm (`javascript:`…) bị react-markdown loại sẵn;
 * - tô màu cú pháp (`rehypeCodeHighlight`) chỉ thêm `span` có class, không thêm HTML khác.
 * Văn bản thường (không có cú pháp markdown) vẫn hiện như cũ: xuống dòng đơn được giữ bằng `whitespace-pre-line`.
 * Cỡ tiêu đề tính theo `em` để giữ tỉ lệ ở mọi nơi dùng (tin nhắn 15px, phiếu duyệt 14px…).
 */

type HastNode = { type: string; value?: string; tagName?: string; properties?: Record<string, unknown>; children?: HastNode[] };

function textOf(node: HastNode | undefined): string {
  if (!node) return '';
  if (node.type === 'text') return node.value ?? '';
  return (node.children ?? []).map(textOf).join('');
}

/** Khối code: thanh trên có tên ngôn ngữ và nút sao chép; nền tối ở cả hai giao diện. */
function CodeBlock({ node, children }: { node?: HastNode; children?: React.ReactNode }) {
  const { t } = useTranslation();
  const code = node?.children?.find((child) => child.type === 'element' && child.tagName === 'code');
  const classes = code?.properties?.className;
  const language = (Array.isArray(classes) ? classes : [])
    .map(String).find((name) => name.startsWith('language-'))?.slice('language-'.length) ?? '';
  const [copied, setCopied] = React.useState(false);
  React.useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 1500);
    return () => window.clearTimeout(timer);
  }, [copied]);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(textOf(code).replace(/\n$/, ''));
      setCopied(true);
    } catch {
      // Trình duyệt chặn clipboard: không làm gì, người dùng vẫn bôi đen để chép được.
    }
  };
  return (
    <div className="my-4 overflow-hidden rounded-xl bg-[var(--code-bg)] text-[var(--code-fg)] first:mt-0 last:mb-0" data-testid="code-block">
      <div className="flex items-center justify-between bg-[var(--code-head)] py-1 pl-4 pr-1.5 text-xs text-[var(--code-muted)]">
        <span className="mono">{language || t('markdown.code')}</span>
        <button type="button" onClick={() => void copy()}
          className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 transition-colors hover:bg-[var(--code-hover)] hover:text-[var(--code-fg)]">
          <MorphIcon icon={copied ? Check : Copy} size={13} />
          <span aria-live="polite">{copied ? t('markdown.copied') : t('markdown.copy')}</span>
        </button>
      </div>
      <pre className="overflow-x-auto px-4 py-3.5 text-[13px] leading-[1.65]">{children}</pre>
    </div>
  );
}

const components: Components = {
  h1: ({ children }) => <h3 className="mt-7 mb-2.5 text-[1.333em] font-semibold leading-snug tracking-[-0.01em] first:mt-0">{children}</h3>,
  h2: ({ children }) => <h3 className="mt-7 mb-2.5 text-[1.333em] font-semibold leading-snug tracking-[-0.01em] first:mt-0">{children}</h3>,
  h3: ({ children }) => <h4 className="mt-6 mb-2 text-[1.067em] font-semibold leading-snug first:mt-0">{children}</h4>,
  h4: ({ children }) => <h5 className="mt-5 mb-1.5 font-semibold first:mt-0">{children}</h5>,
  h5: ({ children }) => <h6 className="mt-5 mb-1.5 font-semibold first:mt-0">{children}</h6>,
  h6: ({ children }) => <h6 className="mt-5 mb-1.5 font-semibold first:mt-0">{children}</h6>,
  p: ({ children }) => <p className="my-3 whitespace-pre-line first:mt-0 last:mb-0">{children}</p>,
  ul: ({ children }) => <ul className="my-3 list-disc pl-6 marker:text-[var(--muted-foreground)] first:mt-0 last:mb-0">{children}</ul>,
  ol: ({ children }) => <ol className="my-3 list-decimal pl-6 marker:text-[var(--muted-foreground)] first:mt-0 last:mb-0">{children}</ol>,
  li: ({ children }) => <li className="my-1.5 whitespace-pre-line pl-1">{children}</li>,
  strong: ({ children }) => <strong className="font-semibold text-[var(--foreground)]">{children}</strong>,
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noopener noreferrer"
      className="text-[var(--blue)] underline underline-offset-[3px] [overflow-wrap:anywhere]">
      {children}
    </a>
  ),
  img: ({ alt, src }) => <span className="text-[var(--muted-foreground)]">{i18n.t('markdown.image', { name: alt || src })}</span>,
  // Inline code và token tô màu: kiểu trong `.markdown` (styles.css) để phân biệt được code trong dòng với khối code.
  code: ({ className, children }) => <code className={`mono ${className ?? ''}`}>{children}</code>,
  pre: ({ node, children }) => <CodeBlock node={node as HastNode | undefined}>{children}</CodeBlock>,
  blockquote: ({ children }) => (
    <blockquote className="my-3 border-l-2 border-[var(--border)] pl-4 text-[var(--muted-foreground)] first:mt-0 last:mb-0">{children}</blockquote>
  ),
  hr: () => <hr className="my-6 border-[var(--border)]" />,
  table: ({ children }) => (
    <div className="my-4 overflow-x-auto rounded-xl border border-[var(--border)] first:mt-0 last:mb-0">
      <table className="w-full border-collapse text-[0.933em] leading-normal [&_tr:last-child>td]:border-b-0">{children}</table>
    </div>
  ),
  th: ({ children, style }) => (
    <th style={style} className="whitespace-nowrap border-b border-[var(--border)] bg-[var(--secondary)] px-3.5 py-2.5 text-left font-semibold">{children}</th>
  ),
  td: ({ children, style }) => (
    <td style={style} className="border-b border-[var(--border)] px-3.5 py-2.5 align-top tabular-nums">{children}</td>
  ),
};

const remarkPlugins: React.ComponentProps<typeof ReactMarkdown>['remarkPlugins'] = [remarkGfm];
const rehypePlugins: React.ComponentProps<typeof ReactMarkdown>['rehypePlugins'] = [rehypeCodeHighlight];

/** "@<tên>" của người/agent được nhắc (`MentionToken`) thành phần tử `span[data-mention]` (ngoài code và link). */
function rehypeMentions(tokens: MentionToken[]) {
  const walk = (node: HastNode) => {
    if (node.type === 'element' && ['code', 'pre', 'a'].includes(node.tagName ?? '')) return;
    if (!node.children) return;
    node.children = node.children.flatMap((child): HastNode[] => {
      if (child.type !== 'text') {
        walk(child);
        return [child];
      }
      return splitMentions(child.value ?? '', tokens).map((part): HastNode => (typeof part === 'string'
        ? { type: 'text', value: part }
        : { type: 'element', tagName: 'span', properties: { dataMention: part.ref }, children: [{ type: 'text', value: part.text }] }));
    });
  };
  return () => (tree: HastNode) => walk(tree);
}

/** @nhắc trong markdown: token nào là nhắc ai, và cách vẽ một lần nhắc (màu theo người/agent — do nơi dùng quyết định). */
export interface MarkdownMentions {
  tokens: MentionToken[];
  render: (ref: string, text: string) => React.ReactNode;
}

/** `trailing`: phần tử nối ngay sau chữ cuối (con trỏ khi stream); đoạn văn cuối thành inline để nó nằm cùng dòng.
 * `leading`: phần tử đứng trước chữ đầu (@agent của tin giao việc); đoạn văn đầu thành inline để nó nằm cùng dòng. */
export function Markdown({ children, className = '', leading, trailing, mentions }: {
  children: string; className?: string; leading?: React.ReactNode; trailing?: React.ReactNode; mentions?: MarkdownMentions;
}) {
  const tokens = mentions?.tokens;
  const render = mentions?.render;
  // Nơi dùng tạo mảng token mới mỗi lần render: so theo nội dung để không dựng lại plugin (và parse lại markdown).
  const tokensKey = tokens?.length ? tokens.map((item) => `${item.ref}\u0000${item.token}`).join('\u0001') : '';
  const plugins = React.useMemo(() => (tokens?.length ? [...rehypePlugins!, rehypeMentions(tokens)] : rehypePlugins),
    [tokensKey]);
  const merged = React.useMemo<Components>(() => (render ? {
    ...components,
    span: ({ node, className: spanClass, children: content }) => {
      const ref = (node as HastNode | undefined)?.properties?.dataMention;
      return typeof ref === 'string' ? <>{render(ref, textOf(node as HastNode))}</>
        : <span className={spanClass}>{content}</span>;
    },
  } : components), [render]);
  /* Parse markdown (remark + GFM + tô màu code) tốn nhiều; luồng chat render lại mỗi khi có chữ stream mới, nên giữ nguyên
     cây đã dựng khi chữ không đổi — React bỏ qua cả nhánh (lag khi agent đang viết, 07/10). */
  // Bộ tô màu tải muộn: chỉ markdown có khối code mới dựng lại khi nó tải xong (một lần).
  const highlighted = React.useSyncExternalStore(subscribeHighlighter, highlighterVersion, highlighterVersion);
  const codeVersion = children.includes('```') || children.includes('~~~') ? highlighted : 0;
  const body = React.useMemo(() => (
    <ReactMarkdown remarkPlugins={remarkPlugins} rehypePlugins={plugins} skipHtml components={merged}>
      {children}
    </ReactMarkdown>
  ), [children, plugins, merged, codeVersion]);
  return (
    <div className={`markdown min-w-0 break-words ${trailing ? '[&>p:nth-last-child(2)]:inline' : ''} ${
      leading ? '[&>p:nth-child(2)]:inline' : ''} ${className}`}>
      {leading}
      {body}
      {trailing}
    </div>
  );
}
