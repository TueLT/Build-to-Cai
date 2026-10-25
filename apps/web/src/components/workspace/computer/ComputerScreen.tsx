import React, { useCallback, useEffect, useImperativeHandle, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import {
  keyMessage, modifiersOf, mouseButton, mouseMessage, textMessages, toViewport, type InputMessage,
} from './liveInput';

/** Ô nhập ẩn luôn giữ một ký tự để Backspace trên bàn phím điện thoại vẫn sinh sự kiện (`deleteContentBackward`). */
const SENTINEL = ' ';
/** Hai lần Esc trong khoảng này: bàn phím rời máy tính (Spec 171 §7); một lần Esc đi vào máy như mọi phím. */
const DOUBLE_ESCAPE_MS = 600;
/** Ngón tay đi xa hơn ngần này (px CSS) là cuộn, không phải chạm. */
const TOUCH_SLOP = 8;
const MULTI_CLICK_MS = 400;

export interface ComputerScreenHandle {
  /** Vẽ một khung hình JPEG; khung tới khi đang giải mã khung trước thì chỉ giữ khung mới nhất. */
  drawFrame: (frame: Blob) => void;
  /** Đưa bàn phím vào máy tính (mở bàn phím ảo trên điện thoại). */
  focusKeyboard: () => void;
}

/**
 * Khung hình trực tiếp của máy tính agent và input của người khi đang điều khiển (Spec 171 §2). Chuột/chạm trên khung →
 * toạ độ viewport của phiên; phím đặc biệt và tổ hợp → tin phím; chữ (gồm bộ gõ tiếng Việt, dán) → tin chữ qua một ô
 * nhập ẩn. Không điều khiển thì khung chỉ để xem: không bắt chuột, phím hay chạm.
 */
export const ComputerScreen = React.forwardRef<ComputerScreenHandle, {
  viewport: readonly number[];
  inControl: boolean;
  send: (message: InputMessage) => boolean;
  /** Mô tả thay thế của khung hình (trang đang mở). */
  label: string;
  onKeyboardRelease?: () => void;
  /** Chiều cao tối đa (CSS, vd. `calc(100dvh - 22rem)`): khung thu hẹp theo đúng tỉ lệ, nằm giữa. */
  maxHeight?: string;
  children?: React.ReactNode;
}>(function ComputerScreen({ viewport, inControl, send, label, onKeyboardRelease, maxHeight, children }, ref) {
  const { t } = useTranslation();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const keyboardRef = useRef<HTMLTextAreaElement>(null);
  const pending = useRef<Blob | null>(null);
  const drawing = useRef(false);
  const lastEscape = useRef(0);
  const lastClick = useRef<{ at: number; x: number; y: number; count: number }>({ at: 0, x: -1, y: -1, count: 0 });
  const touch = useRef<{ id: number; x: number; y: number; lastX: number; lastY: number; scrolling: boolean } | null>(null);
  const move = useRef<{ x: number; y: number; frame: number } | null>(null);
  const sendRef = useRef(send);
  sendRef.current = send;
  const [width, height] = viewport;

  const drawFrame = useCallback((frame: Blob) => {
    pending.current = frame;
    if (drawing.current) return;
    drawing.current = true;
    void (async () => {
      while (pending.current) {
        const next = pending.current;
        pending.current = null;
        try {
          const bitmap = await createImageBitmap(next);
          const canvas = canvasRef.current;
          if (canvas) {
            if (canvas.width !== bitmap.width || canvas.height !== bitmap.height) {
              canvas.width = bitmap.width;
              canvas.height = bitmap.height;
            }
            canvas.getContext('2d')?.drawImage(bitmap, 0, 0);
          }
          bitmap.close();
        } catch {
          // Khung hỏng: bỏ qua, khung sau sẽ vẽ đè.
        }
      }
      drawing.current = false;
    })();
  }, []);

  const resetKeyboard = () => {
    const input = keyboardRef.current;
    if (!input) return;
    input.value = SENTINEL;
    input.setSelectionRange(SENTINEL.length, SENTINEL.length);
  };
  const focusKeyboard = useCallback(() => {
    const input = keyboardRef.current;
    if (!input) return;
    input.focus({ preventScroll: true });
    resetKeyboard();
  }, []);
  useImperativeHandle(ref, () => ({ drawFrame, focusKeyboard }), [drawFrame, focusKeyboard]);

  // Mất quyền điều khiển (trả quyền, agent lấy lại, phiên kết thúc): bàn phím rời máy.
  useEffect(() => {
    if (!inControl && document.activeElement === keyboardRef.current) keyboardRef.current?.blur();
  }, [inControl]);

  const pointOf = (event: { clientX: number; clientY: number }) => {
    const canvas = canvasRef.current;
    return canvas ? toViewport(event.clientX, event.clientY, canvas.getBoundingClientRect(), viewport) : { x: 0, y: 0 };
  };
  const clicksAt = (point: { x: number; y: number }) => {
    const now = performance.now();
    const last = lastClick.current;
    const near = Math.abs(last.x - point.x) < 6 && Math.abs(last.y - point.y) < 6;
    const count = near && now - last.at < MULTI_CLICK_MS ? Math.min(last.count + 1, 3) : 1;
    lastClick.current = { at: now, x: point.x, y: point.y, count };
    return count;
  };

  const onPointerDown = (event: React.PointerEvent<HTMLCanvasElement>) => {
    if (!inControl) return;
    event.preventDefault();
    focusKeyboard();
    if (event.pointerType === 'touch') {
      if (!event.isPrimary) return;
      touch.current = { id: event.pointerId, x: event.clientX, y: event.clientY, lastX: event.clientX, lastY: event.clientY,
        scrolling: false };
      return;
    }
    event.currentTarget.setPointerCapture?.(event.pointerId);
    const point = pointOf(event);
    send(mouseMessage('down', point, { button: mouseButton(event.button), clicks: clicksAt(point), ...modifiersOf(event) }));
  };
  const onPointerMove = (event: React.PointerEvent<HTMLCanvasElement>) => {
    if (!inControl) return;
    const current = touch.current;
    if (event.pointerType === 'touch') {
      if (!current || current.id !== event.pointerId) return;
      if (!current.scrolling && Math.hypot(event.clientX - current.x, event.clientY - current.y) < TOUCH_SLOP) return;
      current.scrolling = true;
      const rect = event.currentTarget.getBoundingClientRect();
      const scale = rect.width ? width / rect.width : 1;
      send(mouseMessage('wheel', pointOf({ clientX: current.x, clientY: current.y }), {
        dx: Math.round((current.lastX - event.clientX) * scale), dy: Math.round((current.lastY - event.clientY) * scale),
      }));
      current.lastX = event.clientX;
      current.lastY = event.clientY;
      return;
    }
    // Di chuột: tối đa một tin mỗi khung hình của trình duyệt, luôn là vị trí mới nhất.
    const point = pointOf(event);
    if (move.current) {
      move.current.x = point.x;
      move.current.y = point.y;
      return;
    }
    const modifiers = modifiersOf(event);
    move.current = { ...point, frame: requestAnimationFrame(() => {
      const latest = move.current;
      move.current = null;
      if (latest) sendRef.current(mouseMessage('move', latest, modifiers));
    }) };
  };
  const onPointerUp = (event: React.PointerEvent<HTMLCanvasElement>) => {
    if (!inControl) return;
    if (event.pointerType === 'touch') {
      const current = touch.current;
      touch.current = null;
      if (!current || current.id !== event.pointerId || current.scrolling) return;
      const point = pointOf({ clientX: current.x, clientY: current.y });
      const clicks = clicksAt(point);
      send(mouseMessage('down', point, { clicks }));
      send(mouseMessage('up', point, { clicks }));
      return;
    }
    const point = pointOf(event);
    send(mouseMessage('up', point, { button: mouseButton(event.button), clicks: lastClick.current.count || 1,
      ...modifiersOf(event) }));
  };

  // Cuộn chuột: listener gốc không passive để chặn trang ngoài cuộn theo.
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !inControl) return undefined;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const unit = event.deltaMode === 1 ? 40 : event.deltaMode === 2 ? height : 1;
      sendRef.current(mouseMessage('wheel', toViewport(event.clientX, event.clientY, canvas.getBoundingClientRect(), viewport), {
        dx: Math.round(event.deltaX * unit), dy: Math.round(event.deltaY * unit), ...modifiersOf(event),
      }));
    };
    canvas.addEventListener('wheel', onWheel, { passive: false });
    return () => canvas.removeEventListener('wheel', onWheel);
  }, [inControl, viewport, height]);

  const onKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Escape') {
      const now = performance.now();
      if (now - lastEscape.current < DOUBLE_ESCAPE_MS) {
        event.preventDefault();
        lastEscape.current = 0;
        keyboardRef.current?.blur();
        onKeyboardRelease?.();
        return;
      }
      lastEscape.current = now;
    }
    const message = keyMessage('down', event.nativeEvent);
    if (!message) return;
    event.preventDefault();
    event.stopPropagation();
    send(message);
  };
  const onKeyUp = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    const message = keyMessage('up', event.nativeEvent);
    if (!message) return;
    event.preventDefault();
    send(message);
  };
  const sendText = (text: string) => {
    for (const message of textMessages(text)) send(message);
  };
  const onInput = (event: React.FormEvent<HTMLTextAreaElement>) => {
    const native = event.nativeEvent as InputEvent;
    if (native.isComposing) return;
    const input = event.currentTarget;
    switch (native.inputType) {
      case 'deleteContentBackward':
        send({ type: 'key', action: 'down', key: 'Backspace', code: 'Backspace', ctrl: false, alt: false, shift: false, meta: false });
        send({ type: 'key', action: 'up', key: 'Backspace', code: 'Backspace', ctrl: false, alt: false, shift: false, meta: false });
        break;
      case 'insertLineBreak':
      case 'insertParagraph':
        send({ type: 'key', action: 'down', key: 'Enter', code: 'Enter', ctrl: false, alt: false, shift: false, meta: false });
        send({ type: 'key', action: 'up', key: 'Enter', code: 'Enter', ctrl: false, alt: false, shift: false, meta: false });
        break;
      default: {
        const text = native.data ?? input.value.slice(SENTINEL.length);
        if (text) sendText(text);
      }
    }
    resetKeyboard();
  };
  const onCompositionEnd = (event: React.CompositionEvent<HTMLTextAreaElement>) => {
    if (event.data) sendText(event.data);
    resetKeyboard();
  };

  return (
    <div className="relative mx-auto w-full overflow-hidden rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--secondary)]"
      style={{ aspectRatio: `${width} / ${height}`,
        ...(maxHeight ? { width: `min(100%, calc((${maxHeight}) * ${width} / ${height}))` } : {}) }}>
      <canvas ref={canvasRef} width={width} height={height} role="img" aria-label={label}
        data-testid="computer-screen" data-in-control={inControl ? 'true' : 'false'}
        className={`block h-full w-full ${inControl ? 'cursor-default touch-none outline outline-2 outline-[var(--selected)]' : 'cursor-not-allowed'}`}
        onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp}
        onPointerCancel={() => { touch.current = null; }}
        onContextMenu={(event) => { if (inControl) event.preventDefault(); }} />
      {inControl && (
        <textarea ref={keyboardRef} aria-label={t('computer.live.keyboard')} data-testid="computer-keyboard"
          autoCapitalize="off" autoComplete="off" autoCorrect="off" spellCheck={false} defaultValue={SENTINEL}
          className="pointer-events-none absolute bottom-0 left-0 h-px w-px resize-none overflow-hidden border-0 p-0 opacity-0"
          onKeyDown={onKeyDown} onKeyUp={onKeyUp} onInput={onInput} onCompositionEnd={onCompositionEnd}
          onPaste={(event) => {
            // Dán: chữ đi thẳng (sự kiện input của trình duyệt có thể không có data cho chữ dán).
            event.preventDefault();
            sendText(event.clipboardData.getData('text/plain'));
          }} />
      )}
      {children}
    </div>
  );
});
