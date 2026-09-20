import React from 'react';

/**
 * Nhãn đánh dấu phần giao diện đang chạy bằng **dữ liệu mô phỏng**, không phải dữ liệu API thật.
 * Dùng cho các màn chưa có route backend (agent list, studio, tools, analytics, hierarchy, mascot).
 */
export const MockDataBadge: React.FC<{ reason?: string; className?: string }> = ({
  reason = 'Chưa có route backend cho phần này.',
  className = '',
}) => (
  <span
    title={reason}
    className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10px] font-semibold uppercase tracking-wider bg-[var(--amber-soft)] text-[var(--amber)] border border-[var(--amber)]/30 ${className}`}
  >
    <span className="w-1.5 h-1.5 rounded-full bg-[var(--amber)]" />
    <span>Dữ liệu mô phỏng</span>
  </span>
);

/** Dải chú thích dài hơn, đặt đầu các trang còn dùng mock. */
export const MockDataNotice: React.FC<{ children?: React.ReactNode; className?: string }> = ({
  children,
  className = '',
}) => (
  <div
    role="note"
    className={`flex items-start gap-2 p-2.5 rounded-lg border border-[var(--amber)]/30 bg-[var(--amber-soft)]/60 text-[11px] leading-relaxed text-[var(--foreground)] ${className}`}
  >
    <MockDataBadge className="flex-none mt-0.5" />
    <span>{children}</span>
  </div>
);
