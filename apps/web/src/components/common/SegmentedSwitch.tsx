import React from 'react';

export interface SegmentedOption<T extends string> {
  value: T;
  label: React.ReactNode;
  /** Phần đếm/nhắc sau nhãn (vd. số ô chưa lưu). */
  badge?: React.ReactNode;
}

/**
 * Chọn một trong vài chế độ xem (Ma trận / Danh sách, Biểu đồ / Danh sách): nút `aria-pressed` trong một nhóm, không phải
 * tablist. `fill`: nhóm rộng tối đa bằng chỗ chứa, các nút chia đều và nhãn dài xuống dòng (điện thoại) thay vì tràn ra ngoài.
 */
export function SegmentedSwitch<T extends string>({ label, options, value, onChange, className = '', fill = false }: {
  label: string; options: SegmentedOption<T>[]; value: T; onChange: (value: T) => void; className?: string; fill?: boolean;
}) {
  return (
    <div role="group" aria-label={label} className={`${fill ? 'flex max-w-full' : 'inline-flex flex-none'} rounded-lg border border-[var(--border)] bg-[var(--sidebar)] p-0.5 ${className}`}>
      {options.map((option) => (
        <button key={option.value} type="button" aria-pressed={value === option.value} onClick={() => onChange(option.value)}
          className={`${fill ? 'min-w-0 flex-1 whitespace-normal' : 'whitespace-nowrap'} rounded-md px-3 py-1 text-xs font-medium transition-colors [@media(pointer:coarse)]:min-h-11 ${value === option.value
            ? 'bg-[var(--background)] text-[var(--foreground)] shadow-[0_1px_2px_rgb(0_0_0/0.08)]'
            : 'text-[var(--muted-foreground)] hover:text-[var(--foreground)]'}`}>
          {option.label}
          {option.badge}
        </button>
      ))}
    </div>
  );
}
