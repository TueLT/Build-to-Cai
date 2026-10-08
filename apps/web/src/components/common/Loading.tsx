import React from 'react';
import { useTranslation } from 'react-i18next';

/**
 * Trạng thái đang tải dùng chung cho mọi màn.
 * - Vùng đang tải mang `aria-busy="true"` (LoadingRegion); xong thì bỏ và thay chỉ báo bằng nội dung thật.
 * - Biết trước bố cục (danh sách, bảng, thẻ) → skeleton giữ đúng hình học để nội dung về không giật layout.
 * - Chờ không có hình dạng nội dung → spinner có `role="status"` kèm chữ.
 */

/** Vòng quay trang trí (không mang nghĩa); dùng trong chỉ báo hoặc dòng trạng thái đã có chữ riêng. */
export function Spinner() {
  return <span aria-hidden="true" className="spin" />;
}

/** Spinner + nhãn chữ, `role="status"`: dùng khi chưa biết nội dung sẽ có hình dạng gì. */
export const LoadingSpinner: React.FC<{ label?: string; className?: string }> = ({ label, className = 'p-3' }) => {
  const { t } = useTranslation();
  return (
    <p role="status" className={`flex items-center gap-2 text-xs text-[var(--muted-foreground)] ${className}`}>
      <Spinner />
      {label ?? t('common.loading')}
    </p>
  );
};

/** Một khối skeleton; truyền kích thước bằng class (vd. `h-3 w-24`). */
export const Skeleton: React.FC<{ className?: string }> = ({ className = 'h-3 w-full' }) => (
  <span aria-hidden="true" className={`skeleton block ${className}`} />
);

/** Skeleton danh sách: `rows` hàng, mỗi hàng một hoặc hai dòng chữ. */
export const SkeletonList: React.FC<{ rows?: number; lines?: 1 | 2; className?: string; rowClassName?: string }> = ({
  rows = 4, lines = 1, className = 'space-y-1', rowClassName = 'px-3 py-2',
}) => (
  <div aria-hidden="true" className={className}>
    {Array.from({ length: rows }, (_, index) => (
      <div key={index} className={`space-y-1.5 ${rowClassName}`}>
        <Skeleton className={`h-3.5 ${index % 2 ? 'w-3/5' : 'w-4/5'}`} />
        {lines === 2 && <Skeleton className="h-3 w-2/5" />}
      </div>
    ))}
  </div>
);

/** Skeleton bảng: giữ khung viền, hàng tiêu đề và số cột giống bảng thật. */
export const SkeletonTable: React.FC<{ columns: number; rows?: number }> = ({ columns, rows = 5 }) => (
  <div aria-hidden="true" className="rounded-xl border border-[var(--border)] bg-[var(--background)] overflow-hidden">
    <div className="flex gap-6 bg-[var(--sidebar)] border-b border-[var(--border)] py-3 px-4">
      {Array.from({ length: columns }, (_, index) => <Skeleton key={index} className="h-3 flex-1" />)}
    </div>
    {Array.from({ length: rows }, (_, row) => (
      <div key={row} className="flex gap-6 border-b border-[var(--border)] last:border-b-0 py-3.5 px-4">
        {Array.from({ length: columns }, (_, index) => (
          <Skeleton key={index} className={`h-3 flex-1 ${index === 0 ? '' : 'max-w-[60%]'}`} />
        ))}
      </div>
    ))}
  </div>
);

/**
 * Vùng có dữ liệu đang về. Khi `loading`: gắn `aria-busy="true"` và hiện `skeleton` (nếu biết bố cục)
 * hoặc spinner `role="status"`. Khi xong: bỏ `aria-busy`, chỉ báo được thay bằng `children`.
 */
export function LoadingRegion({ loading, label, skeleton, className, children }: {
  loading: boolean;
  /** Nhãn chữ cho spinner, và chữ ẩn cho trình đọc màn hình khi dùng skeleton. */
  label?: string;
  skeleton?: React.ReactNode;
  className?: string;
  children?: React.ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <div aria-busy={loading || undefined} className={className}>
      {!loading ? children : skeleton ? (
        <>
          <span className="sr-only">{label ?? t('common.loading')}</span>
          {skeleton}
        </>
      ) : <LoadingSpinner label={label} />}
    </div>
  );
}
