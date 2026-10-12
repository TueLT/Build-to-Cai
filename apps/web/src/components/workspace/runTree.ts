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

/** Thời lượng chạy gọn kiểu Claude Code ("42s", "3m 05s", "1h 02m") cho dòng "Xong · … · thời lượng" (Spec 055 §3). Khác
 * `formatLatency` (agentStats.tsx) cho độ trễ ở bảng thống kê. */
export function formatElapsed(ms: number): string {
  const seconds = Math.max(0, Math.round(ms / 1000));
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ${String(seconds % 60).padStart(2, '0')}s`;
  return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, '0')}m`;
}
