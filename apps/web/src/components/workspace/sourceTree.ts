/**
 * Nguồn của câu trả lời dạng cây hai tầng (phản hồi vòng 2 của Project Lead, mục H): "Dựa trên: <tên nguồn cấp trên,
 * tối đa 2> · +N ›" thay chip "Chi tiết & nguồn · N nguồn".
 *
 * Backend đang thêm vài field tùy chọn cho mỗi `SourceRef` (chưa có trong `schema.d.ts`; kiểu mở rộng cục bộ bên dưới):
 * `title`, `source_kind` (`document` | `data` | `agent_report` | `calculation` | `lookup`), `derived_from` (source_id của
 * các nguồn đầu vào), và với `agent_report`: `agent_id`, `assignment_id`, `message_id`.
 *
 * - Tầng trên: nguồn không nằm trong `derived_from` của nguồn nào khác. Tầng dưới: nguồn trong `derived_from` của nó.
 * - `lookup` (tra cứu phụ) bị ẩn.
 * - `calculation` không liệt kê như nguồn: thành một dòng "Cách tính: N phép tính trên <đầu vào>" dưới mục nó thuộc
 *   về; đầu vào của phép tính đứng vào chỗ của phép tính.
 * - Tin cũ (không có field mới): đoán loại theo provider/locator; không bao giờ hiện id thô ở tầng nhìn thấy.
 *
 * Thuần, không phụ thuộc React.
 */
import type { Message } from '../../api/client';

export type SourceKind = 'document' | 'data' | 'agent_report' | 'calculation' | 'lookup';

/** `SourceRef` kèm các field backend đang thêm (mục H). */
export type SourceRefExt = Message['source_refs'][number] & {
  title?: string | null;
  source_kind?: SourceKind | null;
  derived_from?: string[] | null;
  agent_id?: string | null;
  assignment_id?: string | null;
  message_id?: string | null;
};

/** Dòng "Cách tính" của một mức: các phép tính (để mở xem code/output) và tên các đầu vào. */
export interface CalculationLine {
  calculations: SourceRefExt[];
  inputs: string[];
}

export interface SourceNode {
  ref: SourceRefExt;
  kind: SourceKind;
  /** Tên đọc được (không bao giờ là id thô); null → giao diện dùng nhãn chung theo loại. */
  title: string | null;
  /** Tên tool connector (legacy MCP) để dựng "Dữ liệu từ <tool>". */
  tool: string | null;
  children: SourceNode[];
  calculation: CalculationLine | null;
}

export interface SourceTree {
  nodes: SourceNode[];
  /** Phép tính trực tiếp dưới câu trả lời. */
  calculation: CalculationLine | null;
  /** Số nguồn nhìn thấy (cả hai tầng). */
  count: number;
}

/** Tên tool của evidence MCP cũ (`mcp:<tool_id>:<call_id>`). */
export function legacyTool(source: SourceRefExt): string | null {
  if (source.provider !== 'mcp') return null;
  const match = /^mcp:([A-Za-z0-9_.-]+):[0-9A-Za-z]+$/.exec(source.source_id);
  return match ? match[1] : null;
}

/** Loại nguồn: theo `source_kind`, tin cũ thì đoán theo provider. */
export function kindOf(source: SourceRefExt): SourceKind {
  if (source.source_kind) return source.source_kind;
  if (source.provider === 'sandbox') return 'calculation';
  if (source.provider === 'mcp' || source.provider === 'fixture') return 'data';
  return 'document';
}

/** Tên đọc được của nguồn hoặc null (tin cũ không có tên: giao diện dùng nhãn chung theo loại, không dùng id). */
export function titleOf(source: SourceRefExt): string | null {
  return source.title?.trim() || null;
}

function distinct(sources: SourceRefExt[]): SourceRefExt[] {
  const seen = new Map<string, SourceRefExt>();
  for (const source of sources) if (!seen.has(source.source_id)) seen.set(source.source_id, source);
  return [...seen.values()];
}

/**
 * Dựng cây. `hiddenIds` (Spec 040: nguồn agent con thu thập): không đứng ở tầng trên, nhưng vẫn hiện làm tầng dưới của
 * báo cáo/nguồn dẫn tới nó.
 */
export function buildSourceTree(sources: SourceRefExt[], hiddenIds: readonly string[] = []): SourceTree {
  const all = distinct(sources);
  const byId = new Map(all.map((source) => [source.source_id, source]));
  const hidden = new Set(hiddenIds);
  const referenced = new Set(all.flatMap((source) => source.derived_from ?? []));
  const visible = (source: SourceRefExt | undefined): source is SourceRefExt => !!source && kindOf(source) !== 'lookup';

  /** Nguồn của một mức, phép tính được thay bằng đầu vào của nó (và gom vào dòng "Cách tính"). */
  const level = (refs: SourceRefExt[], seen: Set<string>): { items: SourceRefExt[]; calculation: CalculationLine | null } => {
    const items: SourceRefExt[] = [];
    const calculations: SourceRefExt[] = [];
    const inputs: string[] = [];
    const add = (source: SourceRefExt) => {
      if (seen.has(source.source_id) || !visible(source)) return;
      seen.add(source.source_id);
      if (kindOf(source) !== 'calculation') { items.push(source); return; }
      calculations.push(source);
      for (const id of source.derived_from ?? []) {
        const input = byId.get(id);
        if (!visible(input)) continue;
        const label = titleOf(input);
        if (label && !inputs.includes(label)) inputs.push(label);
        add(input);
      }
    };
    refs.forEach(add);
    return { items, calculation: calculations.length ? { calculations, inputs } : null };
  };

  const topSeen = new Set<string>();
  const top = level(all.filter((source) => !referenced.has(source.source_id) && !hidden.has(source.source_id)), topSeen);
  const shown = new Set(top.items.map((ref) => ref.source_id));
  const nodes = top.items.map((ref): SourceNode => {
    const childRefs = (ref.derived_from ?? []).map((id) => byId.get(id)).filter(visible);
    const below = level(childRefs, new Set([ref.source_id]));
    const children = below.items.map((child): SourceNode => ({
      ref: child, kind: kindOf(child), title: titleOf(child), tool: legacyTool(child), children: [], calculation: null,
    }));
    for (const child of children) shown.add(child.ref.source_id);
    return { ref, kind: kindOf(ref), title: titleOf(ref), tool: legacyTool(ref), children, calculation: below.calculation };
  });
  // Đếm nguồn khác nhau (một nguồn có thể vừa ở tầng trên vừa dưới báo cáo).
  return { nodes, calculation: top.calculation, count: shown.size };
}
