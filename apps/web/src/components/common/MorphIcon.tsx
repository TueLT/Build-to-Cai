import React from 'react';
import {
  MorphIcon as BaseMorphIcon,
  type MorphIconProps as BaseMorphIconProps,
  type MorphHandle,
} from 'morphicons/react';
import { canonicalD } from 'morphicons/dom';
import type { IconNode as LucideIconNode } from 'lucide';
import type { IconInput } from 'morphicons';

export type LucideOrMorphIcon = LucideIconNode | IconInput;

function extractIconNode(icon?: LucideOrMorphIcon): IconInput | undefined {
  if (!icon) return undefined;
  if (typeof icon === 'string') return icon;
  // Lucide vanilla icon node is ['svg', defaultAttrs, children]
  if (Array.isArray(icon) && icon[0] === 'svg' && Array.isArray(icon[2])) {
    return icon[2] as unknown as IconInput;
  }
  return icon as IconInput;
}

export interface MorphIconProps extends Omit<BaseMorphIconProps, 'icon' | 'from' | 'to'> {
  icon?: LucideOrMorphIcon;
  from?: LucideOrMorphIcon;
  to?: LucideOrMorphIcon;
}

/**
 * Cùng `<svg>` mà thư viện vẽ (một `<path>` theo `canonicalD`, đã cache theo icon) nhưng không hook, không effect: mỗi
 * icon của thư viện có 5 hook và một driver tạo trong layout effect, mà mở một hội thoại là vài chục icon (Spec 140 D16).
 */
function StillIcon({ icon, size = 24, color = 'currentColor', strokeWidth = 2, absoluteStrokeWidth, label, spring: _spring,
  progress: _progress, ...rest }: Omit<BaseMorphIconProps, 'icon' | 'from' | 'to' | 'reducedMotion'> & { icon?: IconInput }) {
  const width = absoluteStrokeWidth ? (Number(strokeWidth) * 24) / Number(size) : strokeWidth;
  return (
    <svg xmlns="http://www.w3.org/2000/svg" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color}
      strokeWidth={width} strokeLinecap="round" strokeLinejoin="round" role={label ? 'img' : undefined}
      aria-hidden={label ? undefined : true} {...rest}>
      {label ? <title>{label}</title> : null}
      <path d={icon === undefined ? '' : canonicalD(icon)} />
    </svg>
  );
}

export const MorphIcon = React.forwardRef<MorphHandle, MorphIconProps>(
  // `reducedMotion="user"`: người dùng bật "giảm chuyển động" ở hệ điều hành thì icon đổi ngay, không morph (thư viện mặc
  // định "never" — luôn morph). Nơi dùng vẫn truyền giá trị khác được.
  ({ icon, from, to, reducedMotion = 'user', ...props }, ref) => {
    const node = extractIconNode(icon);
    // Vẽ tĩnh cho tới khi icon đổi lần đầu (hay khi cần điều khiển: ref, from/to). Lúc đó gắn icon của thư viện với icon
    // cũ trước, lượt sau mới đưa icon mới, để vẫn morph từ hình cũ.
    const [first] = React.useState(node);
    const [started, setStarted] = React.useState(false);
    const needsMorph = started || ref != null || from !== undefined || to !== undefined || props.progress !== undefined
      || node !== first;
    React.useEffect(() => {
      if (needsMorph && !started) setStarted(true);
    }, [needsMorph, started]);
    if (!needsMorph) return <StillIcon icon={node} {...props} />;
    return (
      <BaseMorphIcon
        ref={ref}
        reducedMotion={reducedMotion}
        icon={started ? node : first}
        from={extractIconNode(from)}
        to={extractIconNode(to)}
        {...props}
      />
    );
  }
);

MorphIcon.displayName = 'MorphIcon';

export default MorphIcon;
