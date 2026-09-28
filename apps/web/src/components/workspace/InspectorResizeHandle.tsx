import React, { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';

/** Khớp `--inspector-width` mặc định trong styles.css: độ rộng hiện tại là mức tối thiểu. */
export const INSPECTOR_MIN_WIDTH = 320;
const STORAGE_KEY = 'cai.inspector.width';
const KEY_STEP = 24;

/** Tối đa khoảng 1/3 màn hình, không nhỏ hơn mức tối thiểu trên màn hẹp. */
function maxWidth(): number {
  return Math.max(INSPECTOR_MIN_WIDTH, Math.round(window.innerWidth / 3));
}

function clamp(width: number): number {
  return Math.min(Math.max(width, INSPECTOR_MIN_WIDTH), maxWidth());
}

/** Độ rộng Inspector do người dùng kéo; nhớ theo trình duyệt, tự thu lại khi cửa sổ hẹp đi. */
export function useInspectorWidth() {
  const [width, setWidthState] = useState(() => {
    try { return clamp(Number(window.localStorage.getItem(STORAGE_KEY)) || INSPECTOR_MIN_WIDTH); } catch { return INSPECTOR_MIN_WIDTH; }
  });
  const [resizing, setResizing] = useState(false);

  const setWidth = useCallback((next: number) => {
    const value = clamp(next);
    setWidthState(value);
    try { window.localStorage.setItem(STORAGE_KEY, String(value)); } catch { /* chỉ là tiện ích */ }
  }, []);

  useEffect(() => {
    const onResize = () => setWidthState((value) => clamp(value));
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  return { width, setWidth, resizing, setResizing };
}

/** Tay kéo ở mép trái Inspector (chỉ desktop, xem `.inspector-resize-handle` trong styles.css). */
export function InspectorResizeHandle({ width, setWidth, setResizing }: {
  width: number;
  setWidth: (width: number) => void;
  setResizing: (resizing: boolean) => void;
}) {
  const { t } = useTranslation();
  const onPointerDown = (event: React.PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    event.preventDefault();
    const handle = event.currentTarget;
    handle.setPointerCapture(event.pointerId);
    setResizing(true);
    const onMove = (move: PointerEvent) => setWidth(window.innerWidth - move.clientX);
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
    const delta = { ArrowLeft: KEY_STEP, ArrowRight: -KEY_STEP }[event.key];
    if (delta !== undefined) { event.preventDefault(); setWidth(width + delta); }
    else if (event.key === 'Home') { event.preventDefault(); setWidth(INSPECTOR_MIN_WIDTH); }
    else if (event.key === 'End') { event.preventDefault(); setWidth(maxWidth()); }
  };

  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={t('common.resizeInspector')}
      title={t('common.resizeInspector')}
      aria-valuemin={INSPECTOR_MIN_WIDTH}
      aria-valuemax={maxWidth()}
      aria-valuenow={width}
      tabIndex={0}
      className="inspector-resize-handle"
      onPointerDown={onPointerDown}
      onKeyDown={onKeyDown}
      onDoubleClick={() => setWidth(INSPECTOR_MIN_WIDTH)}
    />
  );
}
