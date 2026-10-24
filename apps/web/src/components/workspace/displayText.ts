/**
 * Làm sạch văn bản do agent/platform viết trước khi hiển thị cho người dùng nghiệp vụ (review hành vi agent 01/10/2026):
 *
 * - `stripCitations`: bỏ mã trích dẫn thô model chèn vào văn bản tự do (phạm vi, giả định, câu hỏi mở của kế hoạch), ví dụ
 *   `[51c3…:0]`, `[gsm-ke-hoach/1o4m…#Mục 4]`, `[mcp:fleet_export_kpi:…]`. Nguồn thật của phiếu/tin nhắn vẫn hiện ở khối nguồn
 *   (source_refs), không phụ thuộc chữ trong văn bản.
 * - `replaceRefs`: thay id agent/member (ví dụ `gsm-quan-ly-doi-xe` trong tiêu đề phiếu do platform dựng) bằng tên hiển
 *   thị lấy từ danh bạ; id không có trong danh bạ giữ nguyên (không bịa tên).
 * - `previewText` (Spec 097): chữ xem trước một dòng, không còn markdown, cắt ở ranh giới từ.
 */

// Một mã nguồn: id evidence (32 hex, có thể kèm `:n`), id có tiền tố provider, hoặc `<corpus>/<file>#<mục>`.
const SOURCE_ID = String.raw`(?:[0-9a-f]{32}(?::\d+)?|(?:mcp|sandbox|file|kb|fixture|drive):[^\s\],;]+|[a-z0-9][a-z0-9_-]*\/[A-Za-z0-9_-]{6,}(?:#[^\],;]*)?)`;
const CITATION = new RegExp(String.raw`[ \t]*\[${SOURCE_ID}(?:\s*[,;]\s*${SOURCE_ID})*\]`, 'g');

export function stripCitations(text: string): string;
export function stripCitations(text: string | null | undefined): string | null | undefined;
export function stripCitations(text: string | null | undefined): string | null | undefined {
  if (!text) return text;
  return text.replace(CITATION, '').trim();
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/** Thay từng id (đứng riêng, không là một phần của id dài hơn) bằng tên trong `names`. */
export function replaceRefs(text: string, names: ReadonlyMap<string, string>): string {
  const ids = [...names.keys()].filter((id) => id && names.get(id) && names.get(id) !== id);
  if (!text || !ids.length) return text;
  ids.sort((a, b) => b.length - a.length);
  const pattern = new RegExp(`(?<![\\w-])(?:${ids.map(escapeRegExp).join('|')})(?![\\w-])`, 'g');
  return text.replace(pattern, (id) => names.get(id) ?? id);
}

const previews = new Map<string, string>();
const PREVIEW_CACHE_LIMIT = 2000;

/**
 * Chữ xem trước một dòng (Spec 097): bỏ markdown (code fence giữ nội dung, backtick, nhấn mạnh, gạch ngang, đầu dòng
 * tiêu đề/trích dẫn/danh sách, link và ảnh còn nhãn, thẻ HTML, `|` của bảng, mã trích dẫn), gộp khoảng trắng thành một
 * dấu cách, dài hơn `max` thì cắt ở ranh giới từ gần nhất và thêm "…". `max = Infinity`: không cắt (chữ đầy đủ cho
 * title/tooltip). Chữ lưu ở backend và chỗ hiện đầy đủ giữ markdown.
 */
export function previewText(text: string | null | undefined, max = 150): string {
  if (!text) return '';
  // Cùng tiêu đề được tính lại mỗi lần vẽ (thanh bên, bảng lệnh, thẻ việc), mà hơn chục regex thì chậm (Spec 140 D16).
  const cacheKey = `${max}\u0001${text}`;
  const cached = previews.get(cacheKey);
  if (cached !== undefined) return cached;
  const preview = makePreview(text, max);
  if (previews.size >= PREVIEW_CACHE_LIMIT) previews.clear();
  previews.set(cacheKey, preview);
  return preview;
}

function makePreview(text: string, max: number): string {
  let plain = text
    .replace(/(`{3,}|~{3,})[^\n]*\n?([\s\S]*?)(?:\1|$)/g, '$2')
    .replace(CITATION, '')
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/<((?:https?|mailto):[^>\s]+)>/g, '$1')
    .replace(/<br\s*\/?>/gi, ' ')
    .replace(/<\/?[A-Za-z][\w-]*(?:\s[^<>]*)?\/?>/g, '')
    .replace(/`/g, '')
    .split('\n')
    .filter((line) => !/^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$/.test(line) && !/^\s*([*_-])(?:\s*\1){2,}\s*$/.test(line))
    .map((line) => line
      .replace(/^\s*(?:>\s?)*\s*(?:#{1,6}\s+|[-*+]\s+(?:\[[ xX]\]\s+)?|\d{1,3}[.)]\s+)?/, '')
      .replace(/\|/g, ' '))
    .join('\n')
    .replace(/\*\*|__|~~/g, '')
    .replace(/(^|[^\p{L}\p{N}*])\*(?=\S)([^*\n]*?\S)\*(?![\p{L}\p{N}*])/gu, '$1$2')
    .replace(/(^|[^\p{L}\p{N}_])_(?=\S)([^_\n]*?\S)_(?![\p{L}\p{N}_])/gu, '$1$2')
    .replace(/\s+/g, ' ')
    .trim();
  if (plain.length <= max) return plain;
  const head = plain.slice(0, max + 1);
  const space = head.lastIndexOf(' ');
  plain = (space > 0 ? head.slice(0, space) : plain.slice(0, max)).replace(/[\s.,;:–—-]+$/, '');
  return `${plain}…`;
}
