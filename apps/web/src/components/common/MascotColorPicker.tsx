import React from 'react';
import { useTranslation } from 'react-i18next';
import { MASCOT_COLORS, MASCOT_COLOR_ORDER, type CaiMascotColor } from '../../lib/caiMascotSprite';
import { CaiMascot } from './CaiMascot';

/**
 * Chọn màu mascot đại diện agent (như chọn avatar): mascot xem trước ở bên trái, hàng ô màu tròn ở bên phải.
 * `value = null` là "Tự động" (giao diện tự gán màu từ ID agent); lúc đó mascot xem trước dùng `autoColor`.
 * Là radiogroup: dùng được bằng bàn phím (mũi tên chuyển ô, Tab ra khỏi nhóm).
 */
export function MascotColorPicker({ value, onChange, autoColor, id, taken }: {
  value: CaiMascotColor | null;
  onChange: (color: CaiMascotColor | null) => void;
  /** Màu hiển thị khi đang ở "Tự động". */
  autoColor: CaiMascotColor;
  id?: string;
  /** Màu đã có agent khác dùng → tên agent đó; ô màu bị khóa (màu đang chọn của chính agent này vẫn bấm lại được). */
  taken?: ReadonlyMap<CaiMascotColor, string>;
}) {
  const { t } = useTranslation();
  const shown = value ?? autoColor;
  const options: (CaiMascotColor | null)[] = [null, ...MASCOT_COLOR_ORDER];
  const holder = (color: CaiMascotColor | null) => (color !== null && color !== value ? taken?.get(color) : undefined);
  const move = (event: React.KeyboardEvent, index: number) => {
    const step = event.key === 'ArrowRight' || event.key === 'ArrowDown' ? 1
      : event.key === 'ArrowLeft' || event.key === 'ArrowUp' ? -1 : 0;
    if (!step) return;
    event.preventDefault();
    // Bỏ qua ô đã bị agent khác dùng.
    let next = index;
    do { next = (next + step + options.length) % options.length; } while (holder(options[next]) !== undefined && next !== index);
    onChange(options[next]);
    (event.currentTarget.parentElement?.children[next] as HTMLElement | undefined)?.focus();
  };
  return (
    <div className="flex flex-wrap items-center gap-4">
      <span className="flex h-16 w-24 flex-none items-center justify-center rounded-lg bg-[var(--secondary)]">
        <CaiMascot color={shown} scale={8} className="h-[56px] w-[80px]" />
      </span>
      <div id={id} role="radiogroup" aria-label={t('mascot.title')} className="flex max-w-md flex-wrap gap-2">
        {options.map((color, index) => {
          const selected = value === color;
          const usedBy = holder(color);
          const name = color === null ? t('mascot.auto') : t(`mascot.colors.${color}`);
          const label = usedBy !== undefined ? t('mascot.takenBy', { color: name, agent: usedBy }) : name;
          return (
            <button key={color ?? 'auto'} type="button" role="radio" aria-checked={selected} aria-label={label} title={label}
              disabled={usedBy !== undefined} tabIndex={selected ? 0 : -1} onClick={() => onChange(color)} onKeyDown={(event) => move(event, index)}
              className={`flex h-8 w-8 items-center justify-center rounded-full border-2 text-[10px] font-semibold transition-shadow ${
                selected ? 'border-[var(--foreground)] ring-2 ring-[var(--ring)]'
                  : usedBy !== undefined ? 'cursor-not-allowed border-transparent opacity-30'
                    : 'border-transparent hover:ring-2 hover:ring-[var(--border)]'}`}
              style={color === null ? { background: 'var(--secondary)', borderStyle: 'dashed', borderColor: selected ? undefined : 'var(--border)' }
                : { background: MASCOT_COLORS[color].B }}>
              {color === null ? 'A' : usedBy !== undefined ? '×' : null}
            </button>
          );
        })}
      </div>
    </div>
  );
}
