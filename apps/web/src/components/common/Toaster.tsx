import React, { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { ApiError, describeApiError } from '../../api/client';
import { InlineAlert, type AlertSeverity } from './InlineAlert';

/** Thời gian một thông báo đẩy ở lại trên màn hình; rê chuột / focus vào thì tạm dừng đếm. */
export const TOAST_DURATION_MS = 5000;
const EXIT_MS = 120;

interface ToastItem {
  id: number;
  message: React.ReactNode;
  severity: AlertSeverity;
  action?: React.ReactNode;
  duration: number;
}

export interface ToastOptions {
  severity?: AlertSeverity;
  /** Hành động ở cuối dòng (vd. "Xem"). */
  action?: React.ReactNode;
  /** Mặc định 5 giây. */
  duration?: number;
}

// Kho thông báo dùng chung cho cả app: gọi `toast()` ở bất kỳ đâu, `<Toaster />` (gắn một lần ở gốc) vẽ ra.
let items: ToastItem[] = [];
let nextId = 1;
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((listener) => listener());
const subscribe = (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; };
const snapshot = () => items;

/** Hiện một thông báo đẩy ở góc trên bên phải, tự ẩn sau 5 giây. */
export function toast(message: React.ReactNode, options: ToastOptions = {}): number {
  const id = nextId++;
  items = [...items, { id, message, severity: options.severity ?? 'info', action: options.action, duration: options.duration ?? TOAST_DURATION_MS }];
  emit();
  return id;
}

/** Mức cho kết quả thao tác (toast_plan §1): `success` xanh lá, `warning` vàng, `error` đỏ. */
export const toastSuccess = (message: React.ReactNode, options: Omit<ToastOptions, 'severity'> = {}) => toast(message, { ...options, severity: 'success' });
export const toastWarning = (message: React.ReactNode, options: Omit<ToastOptions, 'severity'> = {}) => toast(message, { ...options, severity: 'warning' });

/**
 * Toast đỏ cho một thao tác thất bại: nội dung là `describeApiError`, kèm mã lỗi và lý do của máy chủ khi có; lỗi không phải `ApiError`
 * dùng `fallback` (hoặc message của lỗi). Thống nhất cách báo lỗi thao tác thay cho mỗi màn tự ghép chuỗi.
 */
export function toastApiError(error: unknown, fallback?: string): number {
  if (error instanceof ApiError) {
    const text = describeApiError(error);
    return toast(
      <>
        {text}
        {error.code ? <span className="ml-1.5 mono text-xs text-[var(--muted-foreground)]">({error.code})</span> : null}
        {/* Lý do cụ thể của máy chủ (vd. "đang giám sát agent") khác mô tả chung thì giữ lại, như ApiErrorBanner. */}
        {error.message && error.message !== text ? <span className="mt-0.5 block text-xs text-[var(--muted-foreground)]">{error.message}</span> : null}
      </>,
      { severity: 'error' },
    );
  }
  return toast(fallback ?? (error instanceof Error ? error.message : String(error)), { severity: 'error' });
}

export function dismissToast(id: number) {
  items = items.filter((item) => item.id !== id);
  emit();
}

/** Xóa mọi thông báo (vd. giữa các test). */
export function clearToasts() {
  items = [];
  emit();
}

function ToastCard({ item }: { item: ToastItem }) {
  const [leaving, setLeaving] = useState(false);
  const [paused, setPaused] = useState(false);
  const remaining = useRef(item.duration);
  const startedAt = useRef(0);

  // Đếm ngược phần thời gian còn lại; tạm dừng khi người dùng đang đọc (rê chuột/focus) — WCAG 2.2.1.
  useEffect(() => {
    if (paused || leaving) return undefined;
    startedAt.current = Date.now();
    const timer = window.setTimeout(() => setLeaving(true), remaining.current);
    return () => {
      window.clearTimeout(timer);
      remaining.current = Math.max(0, remaining.current - (Date.now() - startedAt.current));
    };
  }, [paused, leaving]);

  useEffect(() => {
    if (!leaving) return undefined;
    const timer = window.setTimeout(() => dismissToast(item.id), EXIT_MS);
    return () => window.clearTimeout(timer);
  }, [leaving, item.id]);

  return (
    <div className={`pointer-events-auto ${leaving ? 'animate-fadeOut' : 'animate-fadeIn'}`}
      onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)} onBlur={() => setPaused(false)}>
      {/* Lỗi cần ngắt ngay → `alert`; còn lại do vùng live `polite` của khung chứa đọc. */}
      <InlineAlert severity={item.severity} live={item.severity === 'error' ? 'alert' : undefined} action={item.action}
        onClose={() => setLeaving(true)} className="shadow-[0_8px_24px_rgb(0_0_0/0.12)]">
        {item.message}
      </InlineAlert>
    </div>
  );
}

/** Khung chứa thông báo đẩy (góc trên bên phải, ngay dưới thanh trên cùng để không che chuông/menu): gắn một lần ở gốc app. Vùng live có sẵn từ lúc tải để trình đọc màn hình đọc được thông báo chèn sau. */
export function Toaster() {
  const { t } = useTranslation();
  const list = useSyncExternalStore(subscribe, snapshot, snapshot);
  return createPortal(
    <section aria-label={t('common.statusMessages')} aria-live="polite"
      className="pointer-events-none fixed right-4 top-[calc(var(--topbar-height)+0.5rem)] z-[100] flex w-[min(380px,calc(100vw-2rem))] flex-col gap-2">
      {list.map((item) => <ToastCard key={item.id} item={item} />)}
    </section>,
    document.body,
  );
}
