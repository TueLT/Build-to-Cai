import React from 'react';
import {
  MorphIcon as BaseMorphIcon,
  type MorphIconProps as BaseMorphIconProps,
  type MorphHandle,
} from 'morphicons/react';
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

export const MorphIcon = React.forwardRef<MorphHandle, MorphIconProps>(
  ({ icon, from, to, ...props }, ref) => {
    return (
      <BaseMorphIcon
        ref={ref}
        icon={extractIconNode(icon)}
        from={extractIconNode(from)}
        to={extractIconNode(to)}
        {...props}
      />
    );
  }
);

MorphIcon.displayName = 'MorphIcon';

export default MorphIcon;
