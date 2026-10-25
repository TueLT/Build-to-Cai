import { useSyncExternalStore } from 'react';

/**
 * Cài cAI như ứng dụng (Spec 140 §8d, north-star MO-2). Web đã đủ điều kiện cài của Chrome/Edge (`site.webmanifest` có
 * `start_url`, `display: standalone`, icon 192/512): trình duyệt tự có lối cài (biểu tượng ở thanh địa chỉ, menu). Trang
 * Trợ giúp thêm nút "Cài cAI" khi trình duyệt cho gọi hộp cài (`beforeinstallprompt`, Chrome/Edge), và cách cài tay cho
 * Safari (iPhone/iPad) và trình duyệt khác. Không cần service worker cho việc cài; service worker duy nhất `/sw.js` là của
 * thông báo (bước 7).
 *
 * Sự kiện `beforeinstallprompt` đến sớm, trước khi trang Trợ giúp mở: `captureInstallPrompt` gắn lúc khởi động và giữ sự
 * kiện. Không gọi `preventDefault`, để lối cài sẵn có của trình duyệt vẫn hiện.
 */
interface InstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>;
}

export interface InstallState {
  /** Trình duyệt cho gọi hộp cài ngay (đã có `beforeinstallprompt`). */
  canPrompt: boolean;
  /** Đang chạy như ứng dụng đã cài (cửa sổ riêng) hoặc vừa cài xong. */
  installed: boolean;
}

let deferred: InstallPromptEvent | null = null;
let justInstalled = false;
let snapshot: InstallState = { canPrompt: false, installed: false };
const listeners = new Set<() => void>();

function standalone(): boolean {
  try {
    const iosStandalone = (navigator as Navigator & { standalone?: boolean }).standalone === true;
    return iosStandalone || window.matchMedia?.('(display-mode: standalone)').matches === true;
  } catch {
    return false;
  }
}

function update(): void {
  const next = { canPrompt: deferred !== null, installed: justInstalled || standalone() };
  if (next.canPrompt !== snapshot.canPrompt || next.installed !== snapshot.installed) snapshot = next;
  listeners.forEach((listener) => listener());
}

/** Gắn một lần lúc khởi động (`main.tsx`). */
export function captureInstallPrompt(target: Window = window): void {
  target.addEventListener('beforeinstallprompt', (event) => {
    deferred = event as InstallPromptEvent;
    update();
  });
  target.addEventListener('appinstalled', () => {
    deferred = null;
    justInstalled = true;
    update();
  });
  update();
}

export function useInstallState(): InstallState {
  return useSyncExternalStore((listener) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  }, () => snapshot, () => snapshot);
}

/** Mở hộp cài của trình duyệt. Mỗi sự kiện chỉ gọi được một lần: xong thì bỏ (trình duyệt gửi sự kiện mới nếu vẫn cài được). */
export async function promptInstall(): Promise<'accepted' | 'dismissed' | 'unavailable'> {
  const event = deferred;
  if (!event) return 'unavailable';
  deferred = null;
  try {
    await event.prompt();
    const { outcome } = await event.userChoice;
    if (outcome === 'accepted') justInstalled = true;
    return outcome;
  } catch {
    return 'unavailable';
  } finally {
    update();
  }
}

/** Nền tảng để trang Trợ giúp nêu cách cài tay đúng trước. */
export function installPlatform(userAgent: string = navigator.userAgent): 'ios' | 'android' | 'desktop' {
  if (/iPhone|iPad|iPod/i.test(userAgent) || (/Macintosh/.test(userAgent) && navigator.maxTouchPoints > 1)) return 'ios';
  if (/Android/i.test(userAgent)) return 'android';
  return 'desktop';
}
