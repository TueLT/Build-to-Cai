import type { RunView } from '../../api/client';
import i18n from '../../i18n';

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
  // Đơn vị theo ngôn ngữ giao diện (vi: "3 phút 5 giây", en: "3m 05s"), không trộn đơn vị tiếng Anh vào chữ tiếng Việt.
  if (seconds < 60) return i18n.t('common.duration.s', { s: seconds });
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return i18n.t('common.duration.ms', { m: minutes, s: seconds % 60, ss: String(seconds % 60).padStart(2, '0') });
  return i18n.t('common.duration.hm', { h: Math.floor(minutes / 60), m: minutes % 60, mm: String(minutes % 60).padStart(2, '0') });
}
