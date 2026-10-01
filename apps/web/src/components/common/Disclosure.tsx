import React, { useState } from 'react';
import { ChevronDown, ChevronRight } from 'lucide';
import { MorphIcon } from './MorphIcon';

/** Toggle gọn cho các khối thông tin phụ (phân tích chi tiết, chi tiết kỹ thuật); mặc định đóng. */
export function Disclosure({ label, children }: { label: string; children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        className="flex items-center gap-1.5 text-[11px] font-medium text-[var(--muted-foreground)] hover:text-[var(--foreground)]"
      >
        <MorphIcon icon={open ? ChevronDown : ChevronRight} size={12} />
        {label}
      </button>
      {open && <div className="mt-2">{children}</div>}
    </div>
  );
}
