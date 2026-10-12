import React, { useCallback, useEffect, useMemo, useState } from 'react';

type Side = 'left' | 'right';

/** Tối đa khoảng 1/3 màn hình, không nhỏ hơn mức tối thiểu trên màn hẹp. */
function maxWidth(min: number): number {
  return Math.max(min, Math.round(window.innerWidth / 3));
}

function clamp(width: number, min: number): number {
  return Math.min(Math.max(width, min), maxWidth(min));
}

/**
 * Độ rộng panel do người dùng kéo (sidebar trái, Inspector phải): `min` là độ rộng mặc định trong
 * styles.css, tối đa ~1/3 màn hình, tự thu lại khi cửa sổ hẹp đi. Chỉ giữ trong phiên trang đang mở:
 * tải lại trang thì về độ rộng mặc định (không lưu vào trình duyệt).
 * `legacyStorageKey`: khóa localStorage bản cũ từng lưu độ rộng; xóa đi để giá trị cũ không còn sót lại.
 */
export function usePanelWidth(legacyStorageKey: string, min: number) {
  const [width, setWidthState] = useState(min);
  const [resizing, setResizing] = useState(false);

  useEffect(() => {
    try { window.localStorage.removeItem(legacyStorageKey); } catch { /* storage bị chặn: không có gì để dọn */ }
  }, [legacyStorageKey]);

  const setWidth = useCallback((next: number) => setWidthState(clamp(next, min)), [min]);

  useEffect(() => {
    const onResize = () => setWidthState((value) => clamp(value, min));
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, [min]);

  // Ổn định giữa các lần render để component dùng nó (Sidebar memo) không render lại khi độ rộng không đổi.
  return useMemo(() => ({ width, min, setWidth, resizing, setResizing }), [width, min, setWidth, resizing]);
}

export type PanelWidth = ReturnType<typeof usePanelWidth>;

const KEY_STEP = 24;

/**
 * Tay kéo ở mép trong của panel (chỉ desktop, xem `.panel-resize-handle` trong styles.css).
 * `side` là phía màn hình panel nằm: panel trái kéo mép phải, panel phải kéo mép trái.
 */
export function PanelResizeHandle({ side, panel, label }: { side: Side; panel: PanelWidth; label: string }) {
  const { width, min, setWidth, setResizing } = panel;
  // Kéo về phía giữa màn hình thì panel rộng ra.
  const grow = side === 'left' ? 1 : -1;

  const onPointerDown = (event: React.PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    event.preventDefault();
    const handle = event.currentTarget;
    handle.setPointerCapture(event.pointerId);
    setResizing(true);
    const onMove = (move: PointerEvent) =>
      setWidth(side === 'left' ? move.clientX : window.innerWidth - move.clientX);
    const onUp = () => {
      setResizing(false);
      handle.removeEventListener('pointermove', onMove);
      handle.removeEventListener('pointerup', onUp);
      handle.removeEventListener('pointercancel', onUp);
    };
    handle.addEventListener('pointermove', onMove);
    handle.addEventListener('pointerup', onUp);
    handle.addEventListener('pointercancel', onUp);
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    const delta = { ArrowRight: KEY_STEP * grow, ArrowLeft: -KEY_STEP * grow }[event.key];
    if (delta !== undefined) { event.preventDefault(); setWidth(width + delta); }
    else if (event.key === 'Home') { event.preventDefault(); setWidth(min); }
    else if (event.key === 'End') { event.preventDefault(); setWidth(maxWidth(min)); }
  };

  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      title={label}
      aria-valuemin={min}
      aria-valuemax={maxWidth(min)}
      aria-valuenow={width}
      tabIndex={0}
      className={`panel-resize-handle ${side}`}
      onPointerDown={onPointerDown}
      onKeyDown={onKeyDown}
      onDoubleClick={() => setWidth(min)}
    />
  );
}
