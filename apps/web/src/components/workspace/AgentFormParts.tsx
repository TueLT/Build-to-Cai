import React from 'react';
import { useTranslation } from 'react-i18next';
import { X } from 'lucide';
import { Dropdown } from '../common/Dropdown';
import { MorphIcon } from '../common/MorphIcon';
import { MultiSelect } from '../common/MultiSelect';

/** Phần dùng chung giữa form sửa agent (AgentsView) và form tạo agent (AgentCreateForm). */

// Ô nhập dùng class chung `control` (styles.css), không khai riêng ở đây. Nhãn 12px/500; tiêu đề mục 16px/600 để tách
// rõ với nhãn trường (review UI/UX 06/10 mục 6: h2/nhãn/nội dung cùng cỡ thì form phẳng).
// Nhãn không dùng text-sm mặc định của Tailwind (14px) vốn to hơn các màn khác.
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
      return <li key={id} className="badge info">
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
export function ModelSelect({ catalog, labels, unavailable, value, defaultRef, onChange }: {
  catalog: string[];
  /** Mã mục catalog → tên model thật; thiếu thì hiện mã. */
  labels?: Record<string, string>;
  /** Spec 121 §5: mục org chưa gọi được (chưa có khóa provider, khóa bị từ chối) → lý do; mục đó không chọn được. */
  unavailable?: Record<string, string>;
  value: string;
  defaultRef?: string;
  onChange: (ref: string) => void;
}) {
  const { t } = useTranslation();
  const nameOf = (ref: string) => labels?.[ref] || ref;
  const names = [...new Set(catalog.map(nameOf))];
  // Model đang dùng không còn trong catalog vẫn hiện để người sửa thấy.
  if (!names.includes(nameOf(value))) names.unshift(nameOf(value));
  const usable = (ref: string) => !unavailable?.[ref];
  const pick = (name: string) => {
    if (nameOf(value) === name) return value;
    if (defaultRef && catalog.includes(defaultRef) && nameOf(defaultRef) === name && usable(defaultRef)) return defaultRef;
    return catalog.find(ref => nameOf(ref) === name && usable(ref)) ?? catalog.find(ref => nameOf(ref) === name) ?? value;
  };
  // Một tên model có thể ứng với nhiều mục catalog: chỉ khóa tên khi mọi mục của tên đó đều không gọi được.
  const reasonOf = (name: string) => {
    const refs = catalog.filter(ref => nameOf(ref) === name);
    return refs.length > 0 && refs.every(ref => !usable(ref)) ? unavailable?.[refs[0]] : undefined;
  };
  return <Dropdown width="full" aria-label={t('agents.model')} value={nameOf(value)} onChange={name => onChange(pick(name))}
    options={names.map(name => {
      const reason = name === nameOf(value) ? undefined : reasonOf(name);
      return { value: name, label: name, disabled: Boolean(reason),
        sublabel: reason ? t(`settings.providers.unavailable.${reason}`) : undefined };
    })} />;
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
  const [expanded, setExpanded] = React.useState(false);
  if (!text) return null;
  const long = text.split('\n').length > SHARED_PREVIEW_LINES || text.length > SHARED_PREVIEW_CHARS;
  // Cùng phông và cỡ chữ với ô instructions bên dưới (không dùng <pre>: nó đổi sang phông monospace). Văn bản dài thì thu
  // gọn theo số dòng, bấm "Xem thêm" để mở hết — không có thanh cuộn bên trong.
  return <section className="space-y-1 text-xs" aria-label={t('agents.sharedInstructions')}>
    <div className="font-medium">{t('agents.sharedInstructions')}</div>
    <p className="text-[var(--muted-foreground)]">{t('agents.sharedInstructionsHint')}</p>
    {/* Padding ở khung ngoài, cắt dòng ở khung trong: padding cùng khung với line-clamp để lộ nửa dòng kế tiếp. */}
    <div className="rounded-lg border border-[var(--border)] bg-[var(--background)] p-2 text-xs font-normal">
      <div className={`whitespace-pre-wrap break-words ${long && !expanded ? 'line-clamp-6' : ''}`}>{text}</div>
    </div>
    {long && <ShowMoreButton expanded={expanded} onToggle={() => setExpanded(value => !value)} />}
  </section>;
}

const SHARED_PREVIEW_LINES = 6;
const SHARED_PREVIEW_CHARS = 600;

/**
 * Ô nhiều dòng tự giãn theo nội dung: hiện hết chữ, không có thanh cuộn bên trong. `rows` là số dòng tối thiểu; chiều cao
 * tính lại khi nội dung đổi và khi bề rộng ô đổi (xuống dòng khác đi). `collapseRows` + `collapsed`: nội dung dài hơn
 * `collapseRows` dòng thì báo qua `onLongChange` và, khi `collapsed`, chỉ hiện `collapseRows` dòng đầu.
 */
export function AutoGrowTextarea({ className = '', rows = 2, value, collapseRows, collapsed = false, onLongChange, ...rest }:
  React.TextareaHTMLAttributes<HTMLTextAreaElement> & {
    value: string; collapseRows?: number; collapsed?: boolean; onLongChange?: (long: boolean) => void;
  }) {
  const ref = React.useRef<HTMLTextAreaElement>(null);
  const fit = React.useCallback(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.paddingBottom = '';
    // scrollHeight không gồm viền; box-sizing: border-box nên cộng lại.
    const borders = el.offsetHeight - el.clientHeight;
    const full = el.scrollHeight + borders;
    let height = full;
    if (collapseRows) {
      const style = getComputedStyle(el);
      const line = parseFloat(style.lineHeight) || 16;
      const top = parseFloat(style.paddingTop);
      const limit = collapseRows * line + top + parseFloat(style.paddingBottom) + borders;
      // Chỉ coi là dài khi thừa ít nhất một dòng so với giới hạn (không thu gọn để giấu đúng một dòng).
      const long = full > limit + line;
      onLongChange?.(long);
      if (long && collapsed) {
        // Ô nhập vẽ chữ tràn vào vùng padding đáy nên dòng kế tiếp lộ nửa dòng; bỏ padding đáy, chừa 2px (chưa tới nét
        // chữ của dòng kế) để cắt đúng ranh giới dòng.
        el.style.paddingBottom = '0px';
        height = collapseRows * line + top + 2 + borders;
      }
    }
    el.style.height = `${height}px`;
  }, [collapseRows, collapsed, onLongChange]);
  React.useLayoutEffect(fit, [fit, value]);
  React.useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    let width = el.clientWidth;
    const observer = new ResizeObserver(() => {
      if (el.clientWidth !== width) { width = el.clientWidth; fit(); }
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [fit]);
  return <textarea ref={ref} rows={rows} value={value} className={`${className} resize-none overflow-hidden`} {...rest} />;
}

/** Nhãn + ô instructions tự giãn; dài hơn `INSTRUCTIONS_PREVIEW_ROWS` dòng thì thu gọn, kèm nút Xem thêm / Rút gọn. */
export function InstructionsField({ label, ...textarea }:
  React.ComponentProps<typeof AutoGrowTextarea> & { label: string }) {
  const [long, setLong] = React.useState(false);
  const [expanded, setExpanded] = React.useState(false);
  return <div className="space-y-1">
    <label className={fieldClass}>{label}
      <AutoGrowTextarea {...textarea} collapseRows={INSTRUCTIONS_PREVIEW_ROWS} collapsed={!expanded} onLongChange={setLong} />
    </label>
    {long && <ShowMoreButton expanded={expanded} onToggle={() => setExpanded(value => !value)} />}
  </div>;
}

const INSTRUCTIONS_PREVIEW_ROWS = 10;

/**
 * Nút Xem thêm / Rút gọn. Cố ý là `role="button"` chứ không phải <button>: form cấu hình nằm trong <fieldset disabled>
 * khi chỉ xem (hoặc đang lưu), mà <button> trong đó bị khóa — trong khi người chỉ xem cần đọc hết nội dung nhất.
 */
function ShowMoreButton({ expanded, onToggle }: { expanded: boolean; onToggle: () => void }) {
  const { t } = useTranslation();
  return <span role="button" tabIndex={0} aria-expanded={expanded} onClick={onToggle}
    onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); onToggle(); } }}
    className="inline-block cursor-pointer rounded text-xs font-medium text-[var(--muted-foreground)] hover:text-[var(--foreground)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--ring)]">
    {expanded ? t('agents.showLess') : t('agents.showMore')}
  </span>;
}
