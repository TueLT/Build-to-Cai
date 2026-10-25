/**
 * Hiện diện (Spec 168 §2): server chỉ gửi push ngay khi người dùng không đang xem cAI ở thiết bị nào; đang xem thì đợi
 * (`CAI_NOTIFY_PUSH_DELAY_SECONDS`) vì chuông trong app đã báo. Mỗi tab báo `active` mỗi 60 giây khi đang hiện và có
 * focus; rời tab quá 15 giây (hoặc đóng trang) thì báo `active: false`. Server coi heartbeat cũ hơn 90 giây là đã rời.
 *
 * `device_id` là id ngẫu nhiên của trình duyệt này (không phải dấu vết thiết bị), để hai tab/máy không đè nhau.
 */
import { useEffect } from 'react';
import { reportPresence } from '../api/client';
import { userIsAway } from './browserNotifications';

export const HEARTBEAT_MS = 60_000;
export const AWAY_GRACE_MS = 15_000;
const DEVICE_KEY = 'cai.deviceId';
const DEVICE_PATTERN = /^[A-Za-z0-9_-]{8,64}$/;

// Lần báo gần nhất chưa có trả lời. Báo `active: true` đợi nó xong rồi mới gửi: StrictMode (dev) gắn hook hai lần nên tab
// gửi true, false, true gần như cùng lúc, server xử lý `false` sau cùng thì xóa hiện diện của tab đang xem (push đi ngay
// dù người dùng đang xem). Báo rời gửi ngay vì đóng trang không đợi được.
let inFlight: Promise<void> | null = null;

function randomId(): string {
  const bytes = new Uint8Array(16);
  if (typeof crypto !== 'undefined' && crypto.getRandomValues) crypto.getRandomValues(bytes);
  else for (let index = 0; index < bytes.length; index += 1) bytes[index] = Math.floor(Math.random() * 256);
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

export function presenceDeviceId(): string {
  try {
    const existing = window.localStorage.getItem(DEVICE_KEY);
    if (existing && DEVICE_PATTERN.test(existing)) return existing;
    const created = randomId();
    window.localStorage.setItem(DEVICE_KEY, created);
    return created;
  } catch {
    return randomId(); // storage bị chặn: id theo lần tải trang
  }
}

export function usePresence(devUser: string): void {
  useEffect(() => {
    const deviceId = presenceDeviceId();
    let active = false;
    let lastBeat = 0;
    let awayTimer: ReturnType<typeof setTimeout> | undefined;

    const send = (next: boolean) => {
      if (!next && !active) return;
      const now = Date.now();
      // Heartbeat không dày hơn mỗi phút (quay lại tab liên tục không thành nhiều lần ghi).
      if (next && active && now - lastBeat < HEARTBEAT_MS - 5_000) return;
      active = next;
      if (next) lastBeat = now;
      const report = () => reportPresence(deviceId, next, { devUser, keepalive: !next });
      const request = next && inFlight ? inFlight.then(report) : report();
      const settled = request.then(() => undefined, () => {
        if (next) active = false; // lần sau gửi lại
      });
      inFlight = settled;
      void settled.then(() => {
        if (inFlight === settled) inFlight = null;
      });
    };
    const check = () => {
      if (!userIsAway()) {
        clearTimeout(awayTimer);
        awayTimer = undefined;
        send(true);
      } else if (active && awayTimer === undefined) {
        awayTimer = setTimeout(() => {
          awayTimer = undefined;
          if (userIsAway()) send(false);
        }, AWAY_GRACE_MS);
      }
    };
    const leave = () => { clearTimeout(awayTimer); send(false); };

    check();
    const timer = setInterval(check, HEARTBEAT_MS);
    window.addEventListener('focus', check);
    window.addEventListener('blur', check);
    document.addEventListener('visibilitychange', check);
    window.addEventListener('pagehide', leave);
    return () => {
      clearInterval(timer);
      window.removeEventListener('focus', check);
      window.removeEventListener('blur', check);
      document.removeEventListener('visibilitychange', check);
      window.removeEventListener('pagehide', leave);
      leave();
    };
  }, [devUser]);
}
