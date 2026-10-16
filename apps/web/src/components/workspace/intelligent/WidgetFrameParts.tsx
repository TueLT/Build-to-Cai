import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { Ellipsis, RotateCw, TriangleAlert } from 'lucide';
import type { ArtifactDataError } from '../../../api/client';
import { MorphIcon } from '../../common/MorphIcon';
import { dataStamp } from './useArtifactData';
import type { WidgetSize } from './widgetSpec';

/**
 * Phần chung của khung artifact (Spec 068 §8.3): thẻ trên workspace (`WidgetFrame`) và thẻ dưới câu trả lời
 * (`ArtifactAttachment`) dùng cùng một khung — tiêu đề, mốc số liệu, Làm mới (khi có nguồn), menu ⋯ — nên thẻ đã ghim trông và
 * tương tác y như trong hội thoại. Mặt thẻ chỉ có tiêu đề và nội dung; thông tin phụ (Dựng lại, hội thoại nguồn, cỡ, ẩn,
 * "Version n · agent") nằm trong menu ⋯.
 */

const SIZE_PRESETS: WidgetSize[] = ['s', 'm', 'l'];
const MENU_WIDTH = 224;

/** Mốc ngắn "HH:MM DD/MM" (giờ của máy); mốc không đọc được → null. */
export function shortStamp(asOf: string | null): string | null {
  const stamp = dataStamp(asOf);
  return stamp ? `${stamp.time} ${stamp.date}` : null;
}

/**
 * Mốc số liệu của thẻ + dấu lỗi nguồn (+ nút Làm mới khi `onRefresh`): đặt ở góc phải header. Thẻ dưới câu trả lời chỉ có
 * mốc (ghim vào workspace để làm mới). Lỗi nguồn: dấu cảnh báo, tooltip liệt kê từng nguồn theo mã lỗi (Spec 068 §7.5).
 */
export function CardStamp({ asOf, errors = [], refreshing = false, locked = false, onRefresh }: {
  asOf: string | null; errors?: ArtifactDataError[]; refreshing?: boolean; locked?: boolean; onRefresh?: () => void;
}) {
  const { t } = useTranslation();
  const short = shortStamp(asOf);
  const stamp = dataStamp(asOf);
  const problems = errors.map((error) => `${error.key}: ${t(`intelligentWs.data.error.${error.code}`)}`);
  return (
    <>
      {problems.length > 0 && (
        <span role="img" aria-label={`${t('intelligentWs.data.errorsLabel')}: ${problems.join('; ')}`} title={problems.join('\n')}
          data-testid="data-errors" className="inline-flex flex-none text-[var(--amber)]">
          <MorphIcon icon={TriangleAlert} size={13} />
        </span>
      )}
      {short && stamp && (
        <span data-testid="data-as-of" title={t('intelligentWs.data.asOf', stamp)}
          className="mr-0.5 flex-none whitespace-nowrap text-[11.5px] tabular-nums text-[var(--muted-foreground)]">{short}</span>
      )}
      {onRefresh && (
        <button type="button" disabled={refreshing || locked} onClick={onRefresh} aria-busy={refreshing}
          aria-label={t('intelligentWs.data.refresh')}
          title={refreshing ? t('intelligentWs.data.refreshing') : locked ? t('intelligentWs.data.locked') : t('intelligentWs.data.refresh')}
          className="btn ghost !h-7 !w-7 flex-none !p-0">
          <span className={`inline-flex ${refreshing ? 'animate-spin' : ''}`}><MorphIcon icon={RotateCw} size={13} /></span>
        </button>
      )}
    </>
  );
}

export interface CardMenuItem {
  key: string;
  label: string;
  /** Chữ phụ bên phải ("giữ bố cục"). */
  hint?: string;
  disabled?: boolean;
  onSelect: () => void;
}

/**
 * Menu ⋯ của thẻ: mục thao tác (Dựng lại, Mở hội thoại nguồn…), cỡ nhanh, Ẩn khỏi workspace và dòng chú thích. Chỉ hiện mục
 * áp dụng được cho loại thẻ (thẻ Template không có Dựng lại). Vẽ vào `document.body` (cố định theo nút) để không bị khung
 * thẻ cắt hay bị thẻ bên dưới che.
 */
export function CardMenu({ items, size, onResize, onHide, caption }: {
  items: CardMenuItem[];
  /** Cỡ nhanh đang khớp ô của thẻ (null: đã kéo đổi cỡ tự do); không truyền `onResize` thì không có hàng cỡ. */
  size?: WidgetSize | null;
  onResize?: (size: WidgetSize) => void;
  onHide?: () => void;
  caption?: string;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [place, setPlace] = useState<{ top: number; left: number } | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    if (!open) { setPlace(null); return; }
    const rect = button.current?.getBoundingClientRect();
    if (!rect) return;
    const height = menu.current?.offsetHeight ?? 0;
    const below = rect.bottom + 4;
    const top = below + height > window.innerHeight - 8 && rect.top - height - 4 >= 8 ? rect.top - height - 4 : below;
    setPlace({ top, left: Math.max(8, Math.min(rect.right - MENU_WIDTH, window.innerWidth - MENU_WIDTH - 8)) });
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const close = () => setOpen(false);
    const onDown = (event: MouseEvent) => {
      const target = event.target as Node;
      if (!menu.current?.contains(target) && !button.current?.contains(target)) close();
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { close(); button.current?.focus(); }
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    window.addEventListener('resize', close);
    window.addEventListener('scroll', close, true);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
      window.removeEventListener('resize', close);
      window.removeEventListener('scroll', close, true);
    };
  }, [open]);

  const pick = (action: () => void) => () => { setOpen(false); action(); };
  const row = 'flex w-full items-center justify-between gap-2 rounded-md px-2.5 py-1.5 text-left text-[13px] text-[var(--foreground)] hover:bg-[var(--secondary)] disabled:cursor-not-allowed disabled:opacity-50';
  return (
    <>
      <button ref={button} type="button" className="btn ghost !h-7 !w-7 flex-none !p-0" aria-haspopup="menu" aria-expanded={open}
        aria-label={t('intelligentWs.cardActions')} title={t('intelligentWs.cardActions')} onClick={() => setOpen((value) => !value)}>
        <MorphIcon icon={Ellipsis} size={15} />
      </button>
      {open && createPortal(
        <div ref={menu} role="menu" style={{ top: place?.top ?? 0, left: place?.left ?? 0, width: MENU_WIDTH, visibility: place ? 'visible' : 'hidden' }}
          className="fixed z-[60] rounded-[10px] border border-[var(--border)] bg-[var(--card)] p-1 shadow-lg">
          {items.map((item) => (
            <button key={item.key} type="button" role="menuitem" disabled={item.disabled} onClick={pick(item.onSelect)} className={row}>
              <span>{item.label}</span>
              {item.hint && <span className="text-[11.5px] text-[var(--muted-foreground)]">{item.hint}</span>}
            </button>
          ))}
          {onResize && (
            <div role="group" aria-label={t('intelligentWs.sizeLabel')} className="flex items-center gap-1 px-1.5 pb-1.5 pt-1">
              <span className="flex-1 text-xs text-[var(--muted-foreground)]">{t('intelligentWs.sizeMenu')}</span>
              {SIZE_PRESETS.map((value) => (
                <button key={value} type="button" aria-pressed={size === value} aria-label={t(`intelligentWs.size.${value}`)}
                  onClick={pick(() => onResize(value))}
                  className={`rounded-full border px-2 py-0.5 text-xs ${size === value
                    ? 'border-[var(--foreground)] bg-[var(--foreground)] text-[var(--background)]'
                    : 'border-[var(--border)] text-[var(--foreground)] hover:bg-[var(--secondary)]'}`}>
                  {t(`intelligentWs.sizeShort.${value}`)}
                </button>
              ))}
            </div>
          )}
          {onHide && (
            <button type="button" role="menuitem" onClick={pick(onHide)} className={row}>{t('intelligentWs.hide')}</button>
          )}
          {caption && (
            <>
              <hr className="mx-0.5 my-1 border-0 border-t border-[var(--border)]" />
              <div className="px-2.5 pb-1.5 pt-0.5 text-[11.5px] text-[var(--muted-foreground)]">{caption}</div>
            </>
          )}
        </div>,
        document.body,
      )}
    </>
  );
}
