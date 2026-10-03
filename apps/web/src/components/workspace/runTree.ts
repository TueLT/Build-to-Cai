import type { RunView } from '../../api/client';

/** Toàn bộ run con (mọi cấp) dưới run gốc, kèm độ sâu; chặn vòng lặp child_refs. */
export function descendantRuns(root: RunView, runs: Record<string, RunView>): { run: RunView; depth: number }[] {
  const result: { run: RunView; depth: number }[] = [];
  const walk = (run: RunView, depth: number, seen: Set<string>) => {
    for (const id of run.child_refs) {
      const child = runs[id];
      if (!child || seen.has(id)) continue;
      result.push({ run: child, depth });
      walk(child, depth + 1, new Set(seen).add(id));
    }
  };
  walk(root, 0, new Set([root.run_id]));
  return result;
}

/** Trích câu đầu của một đoạn kết quả (bỏ đánh dấu markdown), để một dòng checklist đọc được. */
export function firstSentence(text: string | null | undefined, limit = 120): string {
  if (!text) return '';
  const plain = text.replace(/\*\*|__/g, '').replace(/^[\s#>*-]+/, '').trim();
  const head = plain.split(/(?<=[.!?…])\s|\n/)[0].trim().replace(/[\s.!?:;]+$/, '');
  return head.length <= limit ? head : `${head.slice(0, limit - 1).trimEnd()}…`;
}
