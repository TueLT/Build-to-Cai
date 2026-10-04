/**
 * Tách "@<tên>" trong chữ thành đoạn thường và đoạn nhắc (phản hồi Project Lead cho Spec 055: @nhắc có màu). Người/agent
 * được nhắc lấy từ `messages.addressed_to` (nguồn đúng); mỗi ref có vài token chấp nhận được ("@<tên đầy đủ>", "@<id>",
 * "@<tên ngắn>"), token dài khớp trước. Thuần, không phụ thuộc React — dùng chung cho chữ thường và markdown.
 */

/** Một token "@…" được coi là nhắc `ref` (`agent:<id>` / `user:<id>`). */
export interface MentionToken {
  token: string;
  ref: string;
}

export type MentionPart = string | { ref: string; text: string };

function escape(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/** Tách `text` theo các token; không khớp gì (hoặc không có token) → một đoạn thường. */
export function splitMentions(text: string, tokens: MentionToken[]): MentionPart[] {
  const usable = tokens.filter((item) => item.token.length > 1);
  if (!text || !usable.length) return [text];
  const byToken = new Map(usable.map((item) => [item.token.toLocaleLowerCase(), item.ref]));
  const ordered = [...byToken.keys()].sort((a, b) => b.length - a.length);
  // Token phải kết thúc ở ranh giới (khoảng trắng, dấu câu, hết chữ) để "@A0" không ăn vào "@A02".
  const pattern = new RegExp(`(${ordered.map(escape).join('|')})(?=$|[\\s.,;:!?)\\]}'"…])`, 'giu');
  const parts: MentionPart[] = [];
  let last = 0;
  for (const match of text.matchAll(pattern)) {
    const index = match.index ?? 0;
    const ref = byToken.get(match[0].toLocaleLowerCase());
    if (!ref) continue;
    if (index > last) parts.push(text.slice(last, index));
    parts.push({ ref, text: match[0] });
    last = index + match[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts.length ? parts : [text];
}
