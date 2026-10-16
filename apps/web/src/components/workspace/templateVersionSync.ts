/**
 * Báo giữa các màn Quản trị khi Template có version mới (tab Template, Role & quyền — Ma trận và Danh sách đều lưu thành
 * Template version mới). Màn khác nghe để tải lại; không có tín hiệu này thì màn còn giữ version cũ và lần lưu sau
 * bị 409 "Template đã có version mới". Chỉ trong một tab trình duyệt; tab khác vẫn dựa vào 409 của server.
 */
import { useEffect, useRef } from 'react';

const EVENT = 'cai:template-version';

export type TemplateVersionSource = 'template-editor' | 'roles' | 'spaces';

interface Detail {
  version: number;
  source: TemplateVersionSource;
}

export function announceTemplateVersion(version: number, source: TemplateVersionSource): void {
  window.dispatchEvent(new CustomEvent<Detail>(EVENT, { detail: { version, source } }));
}

/** Gọi `onVersion` khi màn **khác** `source` vừa lưu Template version mới. */
export function useTemplateVersionUpdates(source: TemplateVersionSource, onVersion: (version: number) => void): void {
  const handler = useRef(onVersion);
  handler.current = onVersion;
  useEffect(() => {
    const listener = (event: Event) => {
      const detail = (event as CustomEvent<Detail>).detail;
      if (detail && detail.source !== source) handler.current(detail.version);
    };
    window.addEventListener(EVENT, listener);
    return () => window.removeEventListener(EVENT, listener);
  }, [source]);
}
