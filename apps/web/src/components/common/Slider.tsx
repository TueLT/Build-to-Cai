import { useId } from 'react';

export interface SliderMark {
  value: number;
  label: string;
}

/**
 * Thanh trượt cho tham số số học hoặc mức rời rạc. Dùng `<input type="range">` gốc nên bàn phím và đọc màn hình
 * hoạt động sẵn; `format` cho chữ hiển thị bên phải nhãn và `aria-valuetext`, `marks` là nhãn dưới thanh (mức rời rạc).
 */
export function Slider({ label, value, min, max, step = 1, onChange, format, marks, disabled = false, hint }: {
  label: string;
  value: number;
  min: number;
  max: number;
  step?: number;
  onChange: (value: number) => void;
  format?: (value: number) => string;
  marks?: SliderMark[];
  disabled?: boolean;
  /** Dòng giải thích dưới thanh. */
  hint?: string;
}) {
  const id = useId();
  const text = format ? format(value) : String(value);
  const span = max - min;
  return <div className="space-y-1">
    <div className="flex items-baseline justify-between gap-2 text-xs font-medium">
      <label htmlFor={id}>{label}</label>
      <span aria-hidden="true" className="tabular-nums text-[var(--foreground)]">{text}</span>
    </div>
    <input id={id} type="range" className="h-5 w-full cursor-pointer accent-[var(--blue)] disabled:cursor-not-allowed disabled:opacity-50"
      min={min} max={max} step={step} value={value} disabled={disabled} aria-valuetext={text}
      onChange={event => onChange(Number(event.target.value))} />
    {marks && marks.length > 1 && span > 0 && <div aria-hidden="true" className="relative h-4 text-[11px] text-[var(--muted-foreground)]">
      {marks.map(mark => {
        const at = (mark.value - min) / span;
        // Đầu/cuối canh lề trong khung để chữ không tràn; mốc giữa canh giữa theo vị trí.
        const style = at === 0 ? { left: 0 } : at === 1 ? { right: 0 } : { left: `${at * 100}%`, transform: 'translateX(-50%)' };
        return <span key={mark.value} className={`absolute whitespace-nowrap ${mark.value === value ? 'font-semibold text-[var(--foreground)]' : ''}`}
          style={style}>{mark.label}</span>;
      })}
    </div>}
    {hint && <p className="text-[11px] text-[var(--muted-foreground)]">{hint}</p>}
  </div>;
}
