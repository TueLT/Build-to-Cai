import type { CaiMascotColor } from './caiMascotSprite';

/** Màu mascot theo `agent_id`: băm ổn định cho agent chưa có trong danh bạ; danh bạ đã nạp thì gán không trùng. */
const AGENT_PALETTE: CaiMascotColor[] = ['blue', 'purple', 'green', 'yellow', 'red'];

function hashIndex(agentId: string): number {
  let hash = 0;
  for (let i = 0; i < agentId.length; i += 1) hash = (hash * 31 + agentId.charCodeAt(i)) >>> 0;
  return hash % AGENT_PALETTE.length;
}

let assigned = new Map<string, CaiMascotColor>();
/** Màu admin đã chọn (lưu trong Template); thắng màu tự gán. */
let chosen = new Map<string, CaiMascotColor>();

/** Gán màu cho cả danh bạ: duyệt theo agent_id (không phụ thuộc thứ tự API), mỗi agent lấy màu băm của nó,
    trùng thì lấy màu trống kế tiếp. Chỉ khi hơn 5 agent mới buộc phải dùng lại màu. Gọi lại với cùng tập id cho cùng kết quả. */
export function assignAgentMascotColors(agentIds: string[], chosenColors: Record<string, CaiMascotColor | null | undefined> = {}): void {
  const next = new Map<string, CaiMascotColor>();
  const used = new Set<number>();
  chosen = new Map(Object.entries(chosenColors).filter((entry): entry is [string, CaiMascotColor] => Boolean(entry[1])));
  // Agent đã có màu do admin chọn không tham gia gán tự động.
  for (const id of [...new Set(agentIds)].sort().filter((agentId) => !chosen.has(agentId))) {
    let index = hashIndex(id);
    if (used.size < AGENT_PALETTE.length) {
      while (used.has(index)) index = (index + 1) % AGENT_PALETTE.length;
      used.add(index);
    }
    next.set(id, AGENT_PALETTE[index]);
  }
  assigned = next;
}

export function agentMascotColor(agentId: string): CaiMascotColor {
  return chosen.get(agentId) ?? assigned.get(agentId) ?? AGENT_PALETTE[hashIndex(agentId)];
}
