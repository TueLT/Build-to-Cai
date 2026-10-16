import React from 'react';
import { useTranslation } from 'react-i18next';
import i18n from '../../i18n';
import ReactMarkdown, { defaultUrlTransform, type Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Check, Copy } from 'lucide';
import { MorphIcon } from './MorphIcon';
import { highlighterVersion, rehypeCodeHighlight, subscribeHighlighter } from './rehypeCodeHighlight';
import { splitMentions, type MentionToken } from './mentionTokens';
import { entityOf, splitEntities, type EntityToken } from './entityTokens';
import { useEntityChips } from './entityChipsContext';
import { patchStreamingTail, splitMarkdownBlocks } from '../../lib/streamingMarkdown';

/**
 * Hiển thị chữ do agent viết (tin nhắn, summary phiếu duyệt, nội dung bàn giao) dạng markdown: tiêu đề, danh sách,
 * **đậm**, `code`, bảng (GFM), khối code có tô màu cú pháp. Nội dung agent là dữ liệu không tin cậy (có thể bị prompt
 * injection), nên:
 * - không render HTML thô (`skipHtml`), không tải ảnh (ảnh nhúng có thể lén gửi dữ liệu ra URL ngoài): ảnh hiện thành chữ;
 * - link mở tab mới với `rel="noopener noreferrer"`; URL nguy hiểm (`javascript:`…) bị react-markdown loại sẵn và hiện thành
 *   chữ; link `cai:` (Spec 083) là link trong app: chip khi có `EntityChipsContext`, không thì chỉ còn nhãn;
 * - tên agent, id skill, `T-n`, `#n` thành chip khi có `EntityChipsContext` (Spec 082);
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

/** Link ngoài mở tab mới. Link bị loại (URL nguy hiểm) hoặc link `cai:` khi không có nơi vẽ chip (chữ đang stream…): chỉ
 * còn nhãn. */
function Anchor({ href, children }: { href?: string; children?: React.ReactNode }) {
  if (!href || href.startsWith('cai:')) return <>{children}</>;
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className="link [overflow-wrap:anywhere]">
      {children}
    </a>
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
  a: ({ href, children }) => <Anchor href={href}>{children}</Anchor>,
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
/** Giữ đích `cai:` (Spec 083) cho renderer `a`; mọi URL khác qua bộ lọc mặc định của react-markdown. */
const urlTransform = (url: string) => (url.startsWith('cai:') ? url : defaultUrlTransform(url));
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

/**
 * Spec 082: tên agent, id skill, `T-n`, `#n` (token của `EntityChipsContext`) thành `span[data-entity]`, ngoài khối code,
 * link và @nhắc. `code` trong dòng mà toàn bộ nội dung là một token (trợ lý quản trị hay viết id trong backtick) cũng thành
 * chip; `code` khác giữ nguyên.
 */
function rehypeEntities(tokens: readonly EntityToken[], tickets: boolean) {
  const options = { tickets };
  const chip = (ref: string, text: string): HastNode => ({
    type: 'element', tagName: 'span', properties: { dataEntity: ref }, children: [{ type: 'text', value: text }] });
  const walk = (node: HastNode) => {
    if (!node.children) return;
    node.children = node.children.flatMap((child): HastNode[] => {
      if (child.type === 'element') {
        if (child.tagName === 'code') {
          const text = textOf(child);
          const ref = entityOf(text, tokens, options);
          return [ref ? chip(ref, text.trim()) : child];
        }
        if (!['pre', 'a'].includes(child.tagName ?? '') && child.properties?.dataMention === undefined) walk(child);
        return [child];
      }
      if (child.type !== 'text') return [child];
      return splitEntities(child.value ?? '', tokens, options).map((part): HastNode => (typeof part === 'string'
        ? { type: 'text', value: part } : chip(part.ref, part.text)));
    });
  };
  return () => (tree: HastNode) => walk(tree);
}

/** @nhắc trong markdown: token nào là nhắc ai, và cách vẽ một lần nhắc (màu theo người/agent — do nơi dùng quyết định). */
export interface MarkdownMentions {
  tokens: MentionToken[];
  render: (ref: string, text: string) => React.ReactNode;
}

/** `leading`: phần tử đứng trước chữ đầu (@agent của tin giao việc); đoạn văn đầu thành inline để nó nằm cùng dòng.
 * Chữ đang stream dùng `StreamingMarkdown` (bên dưới). */
export function Markdown({ children, className = '', leading, mentions }: {
  children: string; className?: string; leading?: React.ReactNode; mentions?: MarkdownMentions;
}) {
  const tokens = mentions?.tokens;
  const render = mentions?.render;
  const chips = useEntityChips();
  const withChips = !!chips && (chips.tokens.length > 0 || chips.tickets);
  // Nơi dùng tạo mảng token mới mỗi lần render: so theo nội dung để không dựng lại plugin (và parse lại markdown).
  const tokensKey = tokens?.length ? tokens.map((item) => `${item.ref}\u0000${item.token}`).join('\u0001') : '';
  // Từ điển chip do provider giữ ổn định (useMemo): so theo tham chiếu.
  const plugins = React.useMemo(() => [
    ...rehypePlugins!,
    ...(tokens?.length ? [rehypeMentions(tokens)] : []),
    ...(withChips ? [rehypeEntities(chips!.tokens, chips!.tickets)] : []),
  ], [tokensKey, withChips, chips?.tokens, chips?.tickets]);
  const renderChip = chips?.render;
  const renderLink = chips?.renderLink;
  const merged = React.useMemo<Components>(() => (render || renderChip ? {
    ...components,
    span: ({ node, className: spanClass, children: content }) => {
      const properties = (node as HastNode | undefined)?.properties;
      const mention = properties?.dataMention;
      if (render && typeof mention === 'string') return <>{render(mention, textOf(node as HastNode))}</>;
      const entity = properties?.dataEntity;
      if (renderChip && typeof entity === 'string') return <>{renderChip(entity, textOf(node as HastNode))}</>;
      return <span className={spanClass}>{content}</span>;
    },
    ...(renderLink ? {
      a: ({ href, children: label }) => (href?.startsWith('cai:') ? <>{renderLink(href, label)}</>
        : <Anchor href={href}>{label}</Anchor>),
    } satisfies Components : {}),
  } : components), [render, renderChip, renderLink]);
  /* Parse markdown (remark + GFM + tô màu code) tốn nhiều; luồng chat render lại mỗi khi có chữ stream mới, nên giữ nguyên
     cây đã dựng khi chữ không đổi — React bỏ qua cả nhánh (lag khi agent đang viết, 07/10). */
  // Bộ tô màu tải muộn: chỉ markdown có khối code mới dựng lại khi nó tải xong (một lần).
  const highlighted = React.useSyncExternalStore(subscribeHighlighter, highlighterVersion, highlighterVersion);
  const codeVersion = children.includes('```') || children.includes('~~~') ? highlighted : 0;
  const body = React.useMemo(() => (
    <ReactMarkdown remarkPlugins={remarkPlugins} rehypePlugins={plugins} skipHtml components={merged}
      urlTransform={urlTransform}>
      {children}
    </ReactMarkdown>
  ), [children, plugins, merged, codeVersion]);
  return (
    <div className={`markdown min-w-0 break-words ${leading ? '[&>p:nth-child(2)]:inline' : ''} ${className}`}>
      {leading}
      {body}
    </div>
  );
}

/* --- Chữ đang stream (Spec 021) --- */

/** Con trỏ cuối chữ khi stream (lớp Tailwind giữ nguyên chuỗi để Tailwind quét được). */
const STREAM_CURSOR_CLASS = 'ml-0.5 inline-block h-4 w-[2px] translate-y-0.5 animate-pulse bg-[var(--foreground)]';

function cursorNode(): HastNode {
  return { type: 'element', tagName: 'span',
    properties: { className: STREAM_CURSOR_CLASS.split(' '), ariaHidden: 'true', dataTestid: 'answer-cursor' }, children: [] };
}

/** Chèn con trỏ ngay sau chữ cuối cùng (trong đoạn văn, mục danh sách, ô bảng, code…) để nó luôn nằm cùng dòng chữ. */
const INLINE_TAGS = new Set(['strong', 'em', 'a', 'del', 'span', 'code']);

function rehypeStreamCursor() {
  return (tree: HastNode) => {
    // Đường đi tới chữ cuối: [cha, vị trí con] từ gốc xuống.
    const lastText = (node: HastNode): [HastNode, number][] | null => {
      const children = node.children ?? [];
      for (let index = children.length - 1; index >= 0; index -= 1) {
        const child = children[index];
        if (child.type === 'text' && (child.value ?? '').trim()) return [[node, index]];
        if (child.type === 'element') {
          const found = lastText(child);
          if (found) return [[node, index], ...found];
        }
      }
      return null;
    };
    const path = lastText(tree);
    if (!path) { (tree.children ??= []).push(cursorNode()); return; }
    // Ra khỏi thẻ trong dòng (đậm, link…) để con trỏ không mang kiểu của chữ cuối.
    let level = path.length - 1;
    while (level > 0 && INLINE_TAGS.has(path[level][0].tagName ?? '')) level -= 1;
    const [parent, index] = path[level];
    parent.children!.splice(index + 1, 0, cursorNode());
  };
}

const cursorPlugins: React.ComponentProps<typeof ReactMarkdown>['rehypePlugins'] = [...rehypePlugins!, rehypeStreamCursor];

/** Một khối markdown, không bọc thẻ: khối đã viết xong không đổi chữ nên React bỏ qua hẳn (không parse lại). */
const MarkdownBlock = React.memo(function MarkdownBlock({ text, cursor }: { text: string; cursor: boolean }) {
  const highlighted = React.useSyncExternalStore(subscribeHighlighter, highlighterVersion, highlighterVersion);
  const codeVersion = text.includes('```') || text.includes('~~~') ? highlighted : 0;
  return React.useMemo(() => (
    <ReactMarkdown remarkPlugins={remarkPlugins} rehypePlugins={cursor ? cursorPlugins : rehypePlugins} skipHtml
      components={components} urlTransform={urlTransform}>
      {text}
    </ReactMarkdown>
  ), [text, cursor, codeVersion]);
});

/**
 * Câu trả lời đang stream: cùng kiểu chữ với `Markdown` (khi tin thật thay vào không nhảy layout), nhưng cắt thành khối ở
 * dòng trống — mỗi khung hình chỉ parse lại khối cuối; khối cuối được vá tạm khi markdown còn dở (`patchStreamingTail`);
 * con trỏ nằm ngay sau chữ cuối.
 */
export function StreamingMarkdown({ text, className = '' }: { text: string; className?: string }) {
  const blocks = splitMarkdownBlocks(text);
  blocks[blocks.length - 1] = patchStreamingTail(blocks[blocks.length - 1]);
  let cursorAt = blocks.length - 1;
  while (cursorAt >= 0 && !blocks[cursorAt].trim()) cursorAt -= 1;
  return (
    <div className={`markdown min-w-0 break-words ${className}`}>
      {blocks.map((block, index) => (block.trim()
        ? <MarkdownBlock key={index} text={block} cursor={index === cursorAt} />
        : null))}
      {cursorAt < 0 && <span aria-hidden="true" data-testid="answer-cursor" className={STREAM_CURSOR_CLASS} />}
    </div>
  );
}
