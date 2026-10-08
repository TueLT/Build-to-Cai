import React from 'react';

export interface AvatarGroupItem {
  key: string;
  /** Tên hiển thị: alt của ảnh. */
  label: string;
  /** Ảnh thật, nếu có; thiếu hoặc tải lỗi thì dùng `fallback`. */
  src?: string;
  /** Avatar chữ cái/mascot dùng khi không có ảnh. */
  fallback: React.ReactNode;
}

export interface AvatarGroupProps {
  items: AvatarGroupItem[];
  /** Số avatar tối đa kể cả avatar "+N" (như `max` của MUI AvatarGroup): quá thì hiện max-1 người và "+N" cho phần còn lại. */
  max?: number;
  /** Đường kính mỗi avatar (px). */
  size?: number;
  className?: string;
}

/** Một avatar tròn: ảnh nếu tải được, lỗi hoặc không có thì avatar dự phòng. */
function GroupAvatar({ item, size }: { item: AvatarGroupItem; size: number }) {
  const [failed, setFailed] = React.useState(false);
  React.useEffect(() => setFailed(false), [item.src]);
  return item.src && !failed ? (
    <img src={item.src} alt={item.label} width={size} height={size} onError={() => setFailed(true)}
      className="block h-full w-full object-cover" />
  ) : (
    item.fallback
  );
}

/**
 * Nhóm avatar xếp chồng (theo AvatarGroup của MUI): avatar tròn, đè nhau bằng lề âm gọn, mỗi avatar có viền cùng màu nền
 * để tách khỏi avatar bên cạnh. Thứ tự cố định theo `items`: avatar đứng trước nằm trên, không đổi khi hover hay render lại.
 * Nhiều hơn `max` thì avatar cuối là "+N" cho số người bị ẩn.
 */
export const AvatarGroup: React.FC<AvatarGroupProps> = ({ items, max = 4, size = 24, className = '' }) => {
  const limit = Math.max(max, 2);
  const overflow = items.length > limit ? items.length - (limit - 1) : 0;
  const shown = overflow > 0 ? items.slice(0, limit - 1) : items;
  const overlap = Math.round(size / 4);
  const ring = 'rounded-full shadow-[0_0_0_2px_var(--background)]';
  return (
    <span className={`inline-flex items-center ${className}`}>
      {shown.map((item, index) => (
        <span key={item.key} data-testid="avatar-group-item"
          className={`inline-flex flex-none overflow-hidden ${ring}`}
          style={{ width: size, height: size, marginLeft: index ? -overlap : 0, zIndex: items.length - index }}>
          <GroupAvatar item={item} size={size} />
        </span>
      ))}
      {overflow > 0 && (
        <span data-testid="avatar-group-overflow"
          className={`inline-flex flex-none select-none items-center justify-center bg-[var(--secondary)] text-[11px] font-semibold text-[var(--muted-foreground)] ${ring}`}
          style={{ width: size, height: size, marginLeft: -overlap, zIndex: 0 }}>
          +{overflow}
        </span>
      )}
    </span>
  );
};
