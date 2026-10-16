/**
 * Spec 082: tên agent, id skill, mã ticket `T-n`, số việc `#n` trong chữ của agent thành chip. Platform nhận diện lúc hiện,
 * không bắt model viết cú pháp riêng (agent viết mention qua chỉ dẫn prompt cho kết quả thất thường). Từ điển token → ref
 * (`agent:<id>`, `skill:<id>`, `ticket:<n>`, `task:<n>`, `proposed:…`) do nơi dùng dựng; token khớp nguyên từ, phân biệt
 * hoa thường, token dài khớp trước, token trùng thì token đứng trước trong danh sách thắng. Token chỉ là một từ chữ thường
 * (skill `remembering`) dễ trùng chữ thường trong câu nên chỉ khớp khi đứng riêng trong `code`. Thuần, không phụ thuộc React.
 */

/** Một token trong chữ được coi là nhắc tới `ref`. */
export interface EntityToken {
  token: string;
  ref: string;
}

export type EntityPart = string | { ref: string; text: string };

export interface EntityOptions {
  /** `T-<số>` thành `ticket:<số>` (viewer dùng được Tickets). */
  tickets?: boolean;
}

const TICKET = 'T-\\d{1,7}';
/** Một từ chữ thường (không gạch nối, số, khoảng trắng): chỉ khớp nguyên `code` (xem `entityOf`). */
const PLAIN_WORD = /^\p{Ll}+$/u;

function escape(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

interface Matcher {
  pattern: RegExp | null;
  byToken: Map<string, string>;
}

const matchers = new WeakMap<readonly EntityToken[], Map<boolean, Matcher>>();

function matcherFor(tokens: readonly EntityToken[], tickets: boolean): Matcher {
  let byOptions = matchers.get(tokens);
  if (!byOptions) { byOptions = new Map(); matchers.set(tokens, byOptions); }
  const cached = byOptions.get(tickets);
  if (cached) return cached;
  const byToken = new Map<string, string>();
  for (const item of tokens) {
    const token = item.token.trim();
    if (token.length > 1 && !byToken.has(token)) byToken.set(token, item.ref);
  }
  const alternatives = [...byToken.keys()].filter((token) => !PLAIN_WORD.test(token))
    .sort((a, b) => b.length - a.length).map(escape);
  if (tickets) alternatives.push(TICKET);
  /* Ranh giới: trước token không phải chữ/số/`_`/`@`/`#` (`@A02` là @nhắc, `abc-A02` không khớp) và không phải "chữ-";
     sau token không phải chữ/số/`_` hay "-chữ" (`new-agent-1` không ăn vào `new-agent-10`, `gsm-a02-x`). */
  const pattern = alternatives.length
    ? new RegExp(`(?<![\\p{L}\\p{N}_@#])(?<![\\p{L}\\p{N}]-)(?:${alternatives.join('|')})(?!-?[\\p{L}\\p{N}_])`, 'gu')
    : null;
  const matcher = { pattern, byToken };
  byOptions.set(tickets, matcher);
  return matcher;
}

function refOf(text: string, matcher: Matcher, tickets: boolean): string | undefined {
  const known = matcher.byToken.get(text);
  if (known) return known;
  const ticket = tickets ? /^T-(\d{1,7})$/.exec(text) : null;
  return ticket ? `ticket:${Number(ticket[1])}` : undefined;
}

/** Tách `text` thành đoạn thường và đoạn nhắc thực thể; không khớp gì → một đoạn thường. */
export function splitEntities(text: string, tokens: readonly EntityToken[], options: EntityOptions = {}): EntityPart[] {
  const tickets = !!options.tickets;
  const matcher = matcherFor(tokens, tickets);
  if (!text || !matcher.pattern) return [text];
  const parts: EntityPart[] = [];
  let last = 0;
  for (const match of text.matchAll(matcher.pattern)) {
    const index = match.index ?? 0;
    const ref = refOf(match[0], matcher, tickets);
    if (!ref) continue;
    if (index > last) parts.push(text.slice(last, index));
    parts.push({ ref, text: match[0] });
    last = index + match[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts.length ? parts : [text];
}

/** Ref của cả đoạn `text` (vd nội dung một `code` trong dòng) khi nó đúng bằng một token; không thì undefined. */
export function entityOf(text: string, tokens: readonly EntityToken[], options: EntityOptions = {}): string | undefined {
  const tickets = !!options.tickets;
  return refOf(text.trim(), matcherFor(tokens, tickets), tickets);
}
