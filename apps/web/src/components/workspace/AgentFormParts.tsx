import React from 'react';
import { useTranslation } from 'react-i18next';
import { X } from 'lucide';
import { Dropdown } from '../common/Dropdown';
import { MorphIcon } from '../common/MorphIcon';
import { MultiSelect } from '../common/MultiSelect';

/** Phần dùng chung giữa form sửa agent (AgentsView) và form tạo agent (AgentCreateForm). */

// Cỡ chữ theo thang chung của app (styles.css: --text-sm 12px cho control, nhãn 12px/500); tiêu đề mục 16px/600 để tách
// rõ với nhãn trường (review UI/UX 06/10 mục 6: h2/nhãn/nội dung cùng cỡ thì form phẳng).
// Control và nhãn không dùng text-sm mặc định của Tailwind (14px) vốn to hơn các màn khác.
export const inputClass = 'w-full rounded-lg border border-[var(--border)] bg-[var(--background)] p-2 text-xs font-normal text-[var(--foreground)] placeholder:text-[var(--muted-foreground)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--blue)]';
export const sectionClass = 'space-y-4';
export const sectionHeadingClass = 'text-base font-semibold';
/** Nhãn + control của một trường form (label bọc input, hoặc div bọc Dropdown). */
export const fieldClass = 'block space-y-1 text-xs font-medium';

export interface ChipOption {
  id: string;
  name: string;
  /** Dòng phụ trong dropdown. */
  description?: string;
}

/** Tool trong dropdown: dòng phụ ghi MCP (nếu là tool connector MCP) và mô tả. */
export function toolChipOption(tool: { tool_id: string; connector?: string | null; description: string }): ChipOption {
  return { id: tool.tool_id, name: tool.tool_id,
    description: tool.connector === 'mcp' ? `MCP — ${tool.description}` : tool.description };
}

/**
 * Dropdown chọn nhiều, chip của các mục đã chọn nằm ngay trong ô (luôn thấy, bỏ nhanh bằng ✕).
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
  // `contents`: chip và nút mở cùng xuống dòng trong khung như một hàng chip liền mạch.
  const chips = values.length > 0 && <ul className="contents" aria-label={t('agents.selected', { label })}>
    {values.map(id => {
      const name = options.find(item => item.id === id)?.name ?? id;
      return <li key={id} className="badge blue">
        <span className="max-w-[16rem] truncate">{name}</span>
        {/* Chặn keydown để Enter/Space bỏ chip thay vì mở menu (MultiSelect nghe keydown ở khung). */}
        <button type="button" className="-mr-1 rounded p-0.5 hover:bg-[var(--background)]"
          aria-label={t('agents.removeItem', { name })} onKeyDown={event => event.stopPropagation()}
          onClick={() => onChange(values.filter(item => item !== id))}>
          <MorphIcon icon={X} size={10} />
        </button>
      </li>;
    })}
  </ul>;
  return <MultiSelect width="full" aria-label={label} placeholder={values.length > 0 ? '' : placeholder} emptyLabel={empty}
    placement="auto" showSelectedInTrigger={false} values={values} onChange={onChange} leading={chips || null}
    options={options.map(option => ({ value: option.id, label: option.name, sublabel: option.description }))} />;
}

/**
 * Chọn model theo tên model thật (ví dụ gpt-5.6-luna), không theo mã mục catalog (model-coordinator…) vì mã đó đọc như tên
 * agent/vai trò và nhiều mã cùng trỏ về một model nên được gộp. Giá trị lưu vẫn là mã mục catalog: giữ mã hiện có nếu cùng
 * model, không thì lấy mã mặc định (nếu cùng model), không thì mã đầu tiên của model đó.
 */
export function ModelSelect({ catalog, labels, value, defaultRef, onChange }: {
  catalog: string[];
  /** Mã mục catalog → tên model thật; thiếu thì hiện mã. */
  labels?: Record<string, string>;
  value: string;
  defaultRef?: string;
  onChange: (ref: string) => void;
}) {
  const { t } = useTranslation();
  const nameOf = (ref: string) => labels?.[ref] || ref;
  const names = [...new Set(catalog.map(nameOf))];
  // Model đang dùng không còn trong catalog vẫn hiện để người sửa thấy.
  if (!names.includes(nameOf(value))) names.unshift(nameOf(value));
  const pick = (name: string) => {
    if (nameOf(value) === name) return value;
    if (defaultRef && catalog.includes(defaultRef) && nameOf(defaultRef) === name) return defaultRef;
    return catalog.find(ref => nameOf(ref) === name) ?? value;
  };
  return <Dropdown width="full" aria-label={t('agents.model')} value={nameOf(value)} onChange={name => onChange(pick(name))}
    options={names.map(name => ({ value: name, label: name }))} />;
}

/** Nhãn + dropdown chọn nhiều có chip, xếp như một ô trong form. */
export function ChipField(props: React.ComponentProps<typeof ChipPicker>) {
  return <fieldset className="min-w-0 space-y-1 text-xs">
    <legend className="mb-1 font-medium">{props.label}</legend>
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

/**
 * Quy ước chung của team (Spec 048): `AGENTS.md` của Template, đứng trước instructions riêng của mọi agent. Chỉ đọc —
 * sửa trong Template (seed version mới); không cấp quyền. Template không có quy ước chung thì không hiện gì.
 */
export function SharedInstructions({ text }: { text?: string | null }) {
  const { t } = useTranslation();
  if (!text) return null;
  return <section className="space-y-1 text-xs" aria-label={t('agents.sharedInstructions')}>
    <div className="font-medium">{t('agents.sharedInstructions')}</div>
    <p className="text-[var(--muted-foreground)]">{t('agents.sharedInstructionsHint')}</p>
    <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-lg border border-[var(--border)] bg-[var(--secondary)] p-2 text-xs font-normal">{text}</pre>
  </section>;
}
