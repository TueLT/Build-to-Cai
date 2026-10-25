import React from 'react';
import type { IconNode } from 'lucide';

const camel = (name: string) => name.replace(/-([a-z])/g, (_, letter: string) => letter.toUpperCase());

/**
 * Icon lucide vẽ thẳng thành `<svg>` (cùng nét với `MorphIcon`), không hook, không effect: cho danh sách dài vẽ lại
 * thường xuyên như bảng lệnh, nơi icon không đổi hình (INP, Spec 140 D16). Icon cần morph thì dùng `MorphIcon`.
 */
export function StaticIcon({ icon, size = 24, className }: { icon: IconNode; size?: number; className?: string }) {
  const children = icon[2] ?? [];
  return (
    <svg xmlns="http://www.w3.org/2000/svg" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden className={className}>
      {children.map(([tag, attrs], index) => React.createElement(tag, {
        key: index, ...Object.fromEntries(Object.entries(attrs).map(([name, value]) => [camel(name), value])),
      }))}
    </svg>
  );
}
