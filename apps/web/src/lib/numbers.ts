/**
 * Lớn nhất / nhỏ nhất của một dãy số, giống `Math.max(...values, floor)` / `Math.min(...values, ceiling)` (cả cách xử lý
 * NaN) nhưng duyệt từng phần tử: spread một mảng rất dài vào lời gọi hàm vượt giới hạn số tham số của trình duyệt.
 */
export function maxOf(values: Iterable<number>, floor = -Infinity): number {
  let result = floor;
  for (const value of values) result = Math.max(result, value);
  return result;
}

export function minOf(values: Iterable<number>, ceiling = Infinity): number {
  let result = ceiling;
  for (const value of values) result = Math.min(result, value);
  return result;
}

/** Dung lượng file cho người đọc: "512 B", "1.2 KB", "3.4 MB", "1.5 GB" (file đính kèm, bộ nhớ agent, bản xuất dữ liệu). */
export function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  if (size < 1024 ** 3) return `${(size / (1024 * 1024)).toFixed(1)} MB`;
  return `${(size / 1024 ** 3).toFixed(1)} GB`;
}
