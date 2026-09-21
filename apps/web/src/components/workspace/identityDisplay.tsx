/**
 * Hiển thị avatar/tên cho các *_ref (assignee_ref, requester_ref...) trả về từ API.
 * Chỉ tra cứu trong danh tính/agent đã biết của app (DEV_PERSONAS, TARGET_AGENTS) — không suy diễn
 * hay bịa tên; nếu ref lạ thì hiển thị chính ref đó, chỉ tính initials/màu để có avatar tối giản.
 */
import React from 'react';
import { DEV_PERSONAS, TARGET_AGENTS } from '../../api/identities';
import { Persona } from '../../types/cai-workspace';

const AVATAR_TONES = ['blue', 'purple', 'green', 'amber'] as const;
export type AvatarTone = (typeof AVATAR_TONES)[number];

function toneFromRef(ref: string): AvatarTone {
  let hash = 0;
  for (let i = 0; i < ref.length; i += 1) hash = (hash * 31 + ref.charCodeAt(i)) >>> 0;
  return AVATAR_TONES[hash % AVATAR_TONES.length];
}

function initialsFromRef(ref: string): string {
  const parts = ref.split(/[-_.]/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return ref.slice(0, 2).toUpperCase();
}

export interface RefDisplay {
  label: string;
  initials: string;
  tone: AvatarTone;
}

export function getRefDisplay(ref: string): RefDisplay {
  const persona = (DEV_PERSONAS as Record<string, Persona>)[ref];
  if (persona) return { label: persona.full, initials: persona.initials, tone: 'blue' };

  const agent = TARGET_AGENTS.find((item) => item.id === ref);
  if (agent) return { label: agent.label, initials: initialsFromRef(ref), tone: toneFromRef(ref) };

  return { label: ref, initials: initialsFromRef(ref), tone: toneFromRef(ref) };
}

export const RefAvatar: React.FC<{
  refId: string;
  size?: 'tiny' | 'md' | 'large';
  className?: string;
}> = ({ refId, size = 'md', className = '' }) => {
  const { initials, tone, label } = getRefDisplay(refId);
  const sizeClass = size === 'md' ? '' : size;
  return (
    <span className={`avatar ${sizeClass} ${tone} ${className}`.trim()} title={label}>
      {initials}
    </span>
  );
};
