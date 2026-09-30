import React from 'react';
import { useTranslation } from 'react-i18next';
import { X } from 'lucide';
import { MorphIcon } from '../common/MorphIcon';
import { MultiSelect } from '../common/MultiSelect';

/** Phần dùng chung giữa form sửa agent (AgentsView) và form tạo agent (AgentCreateForm). */

export const inputClass = 'w-full rounded-lg border border-[var(--border)] bg-[var(--background)] p-2 text-sm text-[var(--foreground)] placeholder:text-[var(--muted-foreground)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--blue)]';
export const sectionClass = 'space-y-4';
export const sectionHeadingClass = 'text-base font-semibold';

// Chip tool theo mức rủi ro: R đọc nội bộ, RX đọc từ ngoài (dữ liệu không tin cậy), W/X ghi/thực thi.
const RISK_TONE: Record<string, string> = { R: 'blue', RX: 'amber', W: 'red', X: 'red' };

export interface ChipOption {
  id: string;
  name: string;
  /** Chữ trên chip khi đã chọn; mặc định là `name`. */
  chip?: string;
  /** Class màu của `.badge`; mặc định `blue`. */
  tone?: string;
  /** Dòng phụ trong dropdown. */
  description?: string;
}

/** Tool kèm risk tier: chip `id · tier` tô màu theo mức rủi ro, dropdown hiện mức rủi ro/MCP/mô tả. */
export function toolChipOption(tool: { tool_id: string; risk_tier: string; connector?: string | null; description: string },
  riskLabel: string): ChipOption {
  const kind = tool.connector === 'mcp' ? ' · MCP' : '';
  return { id: tool.tool_id, name: tool.tool_id, chip: `${tool.tool_id} · ${tool.risk_tier}`, tone: RISK_TONE[tool.risk_tier],
    description: `${riskLabel} ${tool.risk_tier}${kind} — ${tool.description}` };
}

/**
 * Dropdown chọn nhiều + chip của các mục đã chọn bên dưới (luôn thấy, bỏ nhanh bằng ✕).
 * Id đã chọn nhưng không còn trong `options` vẫn hiện chip theo id để người sửa thấy và bỏ được.
 */
export function ChipPicker({ label, placeholder, empty, options, values, onChange }: {
  label: string;
  placeholder: string;
  empty: string;
  options: ChipOption[];
  values: string[];
  onChange: (values: string[]) => void;
}) {
  const { t } = useTranslation();
  return <>
    <MultiSelect width="full" aria-label={label} placeholder={placeholder} emptyLabel={empty}
      placement="auto" showSelectedInTrigger={false} values={values} onChange={onChange}
      options={options.map(option => ({ value: option.id, label: option.name, sublabel: option.description }))} />
    {values.length > 0 && <ul className="mt-2 flex flex-wrap gap-1.5" aria-label={t('agents.selected', { label })}>
      {values.map(id => {
        const option = options.find(item => item.id === id);
        const name = option?.chip ?? option?.name ?? id;
        return <li key={id} className={`badge ${option?.tone ?? 'blue'}`}>
          <span className="max-w-[16rem] truncate">{name}</span>
          <button type="button" className="-mr-1 rounded p-0.5 hover:bg-[var(--background)]"
            aria-label={t('agents.removeItem', { name })} onClick={() => onChange(values.filter(item => item !== id))}>
            <MorphIcon icon={X} size={10} />
          </button>
        </li>;
      })}
    </ul>}
  </>;
}

/** Nhãn + dropdown chọn nhiều có chip, xếp như một ô trong form. */
export function ChipField(props: React.ComponentProps<typeof ChipPicker>) {
  return <fieldset className="min-w-0 space-y-1 text-sm">
    <legend className="mb-1">{props.label}</legend>
    <ChipPicker {...props} />
  </fieldset>;
}

/**
 * Thanh nút dính sát đáy vùng cuộn: form dài không đẩy nút chính khỏi màn hình. Sticky tính theo content box
 * của <main>, nên trang Agents bỏ padding đáy của <main> (App.tsx) để thanh chạm đáy khung nhìn.
 */
export function StickyActionBar({ highlight = false, children }: { highlight?: boolean; children: React.ReactNode }) {
  return <div className={`sticky bottom-0 z-10 flex flex-wrap items-center gap-2 border-t bg-[var(--background)] py-3 ${
    highlight ? 'border-[var(--amber)]' : 'border-[var(--border)]'}`}>
    {children}
  </div>;
}
