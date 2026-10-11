/**
 * Làm sạch văn bản do agent/platform viết trước khi hiển thị cho người dùng nghiệp vụ (review hành vi agent 01/10/2026):
 *
 * - `stripCitations`: bỏ mã trích dẫn thô model chèn vào văn bản tự do (phạm vi, giả định, câu hỏi mở của kế hoạch), ví dụ
 *   `[51c3…:0]`, `[gsm-ke-hoach/1o4m…#Mục 4]`, `[mcp:fleet_export_kpi:…]`. Nguồn thật của phiếu/tin nhắn vẫn hiện ở khối nguồn
 *   (source_refs), không phụ thuộc chữ trong văn bản.
 * - `replaceRefs`: thay id agent/member (ví dụ `gsm-quan-ly-doi-xe` trong tiêu đề phiếu do platform dựng) bằng tên hiển
 *   thị lấy từ danh bạ; id không có trong danh bạ giữ nguyên (không bịa tên).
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
