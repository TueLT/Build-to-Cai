/**
 * Markdown đang stream (Spec 021):
 * - `splitMarkdownBlocks`: cắt chữ thành các khối ở dòng trống để khối đã viết xong không phải parse lại mỗi khung
 *   hình — chỉ khối cuối đổi. Không cắt trong khối code, không cắt khi dòng sau thụt lề hoặc là mục danh sách (danh sách
 *   rời, nội dung tiếp của mục), để mỗi khối render giống như khi nằm trong cả văn bản.
 * - `patchStreamingTail`: khối cuối đang viết dở thì vá tạm để chữ không đổi kiểu đột ngột: đóng khối code / `**` /
 *   `~~` / `` ` `` còn mở, giấu dòng cuối chưa có chữ (chỉ có `#`, `-`, số thứ tự…), hàng bảng chưa xong và hàng tiêu đề
 *   bảng chưa có hàng phân cách.
 */

const FENCE = /^ {0,3}(`{3,}|~{3,})/;
const LIST_ITEM = /^ {0,3}([-*+]|\d{1,9}[.)])(\s|$)/;
/** Dòng chưa có chữ: chỉ ký hiệu markdown (tiêu đề, gạch đầu dòng, số thứ tự, gạch setext, ống bảng…). */
const MARKUP_ONLY = /^[\s#>*+\-=_|`~:\d.)]*$/;

type Fence = { char: string; size: number };

function fenceOf(line: string): Fence | null {
  const match = FENCE.exec(line);
  return match ? { char: match[1][0], size: match[1].length } : null;
}

const FENCE_CLOSE = /^ {0,3}(`{3,}|~{3,})\s*$/;

function closes(line: string, open: Fence): boolean {
  const match = FENCE_CLOSE.exec(line);
  return !!match && match[1][0] === open.char && match[1].length >= open.size;
}

/** Cắt thành các khối; nối lại (`join('')`) đúng bằng chữ gốc. */
export function splitMarkdownBlocks(text: string): string[] {
  const lines = text.split('\n');
  const blocks: string[] = [];
  let current: string[] = [];
  let fence: Fence | null = null;
  let afterBlank = false;
  lines.forEach((line, index) => {
    if (fence) {
      if (closes(line, fence)) fence = null;
      current.push(line);
      return;
    }
    const blank = line.trim() === '';
    // Dòng cuối chưa xong mà chưa có chữ (`-`, `1`, `#`…) thì chưa biết nó là gì: chưa cắt.
    const unsure = index === lines.length - 1 && MARKUP_ONLY.test(line);
    if (afterBlank && !blank && !unsure && current.length && !/^\s/.test(line) && !LIST_ITEM.test(line)) {
      blocks.push(`${current.join('\n')}\n`);
      current = [];
    }
    fence = fenceOf(line);
    current.push(line);
    afterBlank = blank;
  });
  blocks.push(current.join('\n'));
  return blocks;
}

/** Số lần `marker` xuất hiện ngoài code trong đoạn. */
function countOutsideCode(text: string, marker: string): number {
  let count = 0;
  let inCode = false;
  for (let at = 0; at < text.length; at += 1) {
    if (text[at] === '`') { inCode = !inCode; continue; }
    if (!inCode && text.startsWith(marker, at)) { count += 1; at += marker.length - 1; }
  }
  return count;
}

/** Dấu còn mở ở cuối đoạn: sau nó đã có chữ thì đóng tạm, chưa có chữ thì bỏ dấu. */
function closeMarker(paragraph: string, marker: string, count: number): string {
  if (count % 2 === 0) return paragraph;
  const at = paragraph.lastIndexOf(marker);
  if (paragraph.slice(at + marker.length).trim() === '') return paragraph.slice(0, at).trimEnd();
  return paragraph.trimEnd() + marker;
}

const isTableRow = (line: string | undefined) => !!line && line.trimStart().startsWith('|');

/** Vá khối cuối đang viết dở để render tạm (không đổi chữ gốc). */
export function patchStreamingTail(block: string): string {
  let lines = block.split('\n');
  const lastComplete = block.endsWith('\n');

  // Đang trong khối code: đóng tạm để code hiện như code ngay; dòng mở rào vừa gõ (chưa xuống dòng) thì giấu.
  let fence: Fence | null = null;
  let fenceLine = -1;
  lines.forEach((line, index) => {
    if (fence) { if (closes(line, fence)) fence = null; return; }
    fence = fenceOf(line);
    if (fence) fenceLine = index;
  });
  if (fence) {
    const open = fence as Fence;
    if (fenceLine === lines.length - 1) return lines.slice(0, -1).join('\n').trimEnd();
    return `${block}${lastComplete ? '' : '\n'}${open.char.repeat(open.size)}`;
  }

  // Dòng cuối chưa xong: chưa có chữ, hoặc là hàng bảng → giấu tới khi rõ.
  const tail = lines[lines.length - 1];
  if (!lastComplete && tail.trim() !== '' && (MARKUP_ONLY.test(tail) || isTableRow(tail))) lines = lines.slice(0, -1);
  while (lines.length && lines[lines.length - 1].trim() === '') lines = lines.slice(0, -1);
  // Hàng tiêu đề bảng chưa có hàng phân cách: GFM chưa coi là bảng (hiện như đoạn có dấu `|`) → giấu tới khi đủ.
  if (isTableRow(lines[lines.length - 1]) && !isTableRow(lines[lines.length - 2])) lines = lines.slice(0, -1);
  const text = lines.join('\n').trimEnd();

  // Dấu nhấn chỉ đóng trong đoạn cuối (dòng trống ngăn, markdown không nối qua).
  const split = text.lastIndexOf('\n\n');
  const head = split === -1 ? '' : text.slice(0, split + 2);
  let paragraph = split === -1 ? text : text.slice(split + 2);
  paragraph = closeMarker(paragraph, '**', countOutsideCode(paragraph, '**'));
  paragraph = closeMarker(paragraph, '~~', countOutsideCode(paragraph, '~~'));
  paragraph = closeMarker(paragraph, '`', (paragraph.match(/`/g) ?? []).length);
  return head + paragraph;
}
