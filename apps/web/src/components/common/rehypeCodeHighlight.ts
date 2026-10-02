import { createLowlight } from 'lowlight';
import bash from 'highlight.js/lib/languages/bash';
import javascript from 'highlight.js/lib/languages/javascript';
import json from 'highlight.js/lib/languages/json';
import python from 'highlight.js/lib/languages/python';
import sql from 'highlight.js/lib/languages/sql';
import typescript from 'highlight.js/lib/languages/typescript';
import xml from 'highlight.js/lib/languages/xml';
import yaml from 'highlight.js/lib/languages/yaml';

/**
 * Tô màu cú pháp cho khối code trong markdown của agent. Chỉ đăng ký vài ngôn ngữ hay gặp (bundle nhỏ hơn nhiều so
 * với nạp cả bộ `common` của highlight.js); ngôn ngữ khác hoặc khối không ghi ngôn ngữ giữ nguyên chữ thường.
 * Chỉ thay nội dung `<pre><code>` bằng các `span` có class `hljs-*`, không thêm HTML khác.
 */
const lowlight = createLowlight({ bash, javascript, json, python, sql, typescript, xml, yaml });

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
    if (language && lowlight.registered(language)) {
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
