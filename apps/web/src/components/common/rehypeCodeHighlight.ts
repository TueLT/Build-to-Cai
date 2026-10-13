import type { createLowlight } from 'lowlight';

/**
 * Tô màu cú pháp cho khối code trong markdown của agent; ngôn ngữ chưa đăng ký hoặc khối không ghi ngôn ngữ giữ nguyên chữ
 * thường. Chỉ thay nội dung `<pre><code>` bằng các `span` có class `hljs-*`, không thêm HTML khác.
 *
 * Bộ tô màu (~55 KB minified) tải muộn (codeHighlighter.ts, chunk riêng): lần đầu gặp khối code có ngôn ngữ thì khối hiện
 * chữ thường và bắt đầu tải; tải xong `highlighterVersion` tăng, Markdown có khối code dựng lại một lần với màu.
 */
type Lowlight = ReturnType<typeof createLowlight>;
let lowlight: Lowlight | null = null;
let loading: Promise<void> | null = null;
let version = 0;
const listeners = new Set<() => void>();

export function loadHighlighter(): Promise<void> {
  loading ??= import('./codeHighlighter').then((module) => {
    lowlight = module.lowlight;
    version += 1;
    listeners.forEach((listener) => listener());
  }).catch(() => { loading = null; });
  return loading;
}

/** Cho `useSyncExternalStore` trong Markdown: đổi khi bộ tô màu vừa tải xong. */
export function subscribeHighlighter(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}
export const highlighterVersion = () => version;

type HastNode = {
  type: string;
  tagName?: string;
  value?: string;
  properties?: Record<string, unknown>;
  children?: HastNode[];
};

function textOf(node: HastNode): string {
  if (node.type === 'text') return node.value ?? '';
  return (node.children ?? []).map(textOf).join('');
}

function highlight(node: HastNode, parent: HastNode | undefined): void {
  if (node.type === 'element' && node.tagName === 'code' && parent?.tagName === 'pre') {
    const classes = Array.isArray(node.properties?.className) ? node.properties.className.map(String) : [];
    const language = classes.find((name) => name.startsWith('language-'))?.slice('language-'.length);
    if (language && !lowlight) void loadHighlighter();
    if (language && lowlight?.registered(language)) {
      node.children = lowlight.highlight(language, textOf(node)).children as HastNode[];
      node.properties = { ...node.properties, className: [...classes, 'hljs'] };
    }
    return;
  }
  node.children?.forEach((child) => highlight(child, node));
}

export function rehypeCodeHighlight() {
  return (tree: HastNode) => highlight(tree, undefined);
}
