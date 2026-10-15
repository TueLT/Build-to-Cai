/**
 * Hiển thị avatar/tên cho các *_ref (assignee_ref, requester_ref, agent_ref...) trả về từ API.
 * Tên lấy từ danh bạ thật (`GET /members`) qua DirectoryContext; ref chưa có trong danh bạ (member
 * của org khác, hoặc danh bạ chưa tải) thì hiển thị chính ref đó — không suy diễn hay bịa tên.
 */
import React, { useCallback, useMemo } from 'react';
import type { MemberView } from '../../api/client';
import { initialsOf } from '../../api/identities';
import { useDirectory } from '../../api/useDirectory';
import { replaceRefs } from './displayText';
import i18n from '../../i18n';

const TEMPLATE_ADMINS_PREFIX = 'template-admins:';

const AVATAR_TONES = ['info', 'purple', 'green', 'amber'] as const;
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
  kind: MemberView['kind'] | null;
}

export function getRefDisplay(ref: string, members?: Map<string, MemberView>): RefDisplay {
  const member = members?.get(ref);
  if (member) {
    return { label: member.display_name, initials: initialsOf(member.display_name), tone: toneFromRef(ref), kind: member.kind };
  }
  // Nhóm người duyệt do platform dựng (`template-admins:<org_id>`): hiện tên nhóm, không hiện mã.
  if (ref.startsWith(TEMPLATE_ADMINS_PREFIX)) {
    const label = i18n.t('common.templateAdmins');
    return { label, initials: initialsOf(label), tone: toneFromRef(ref), kind: null };
  }
  return { label: ref, initials: initialsFromRef(ref), tone: toneFromRef(ref), kind: null };
}

/** `(ref) => RefDisplay` theo danh bạ hiện tại. Spec 054 §6: agent chưa có trong danh sách member (vd member chưa tải,
 * agent chỉ có ở `GET /agents`) vẫn hiện tên của agent, không hiện `agent_id`. */
export function useRefDisplay(): (ref: string) => RefDisplay {
  const { members, agents } = useDirectory();
  const agentNames = useMemo(() => new Map(agents.map((agent) => [agent.agent_id, agent.name])), [agents]);
  return useCallback((ref: string) => {
    const display = getRefDisplay(ref, members);
    const name = display.kind === null ? agentNames.get(ref) : undefined;
    return name ? { ...display, label: name, initials: initialsOf(name), kind: 'agent' } : display;
  }, [members, agentNames]);
}

/**
 * Phản hồi #14: tooltip của tên (người, agent) là vai trò / mô tả, không bao giờ là id thô (`gsm-quan-ly-doi-xe`,
 * `user-fleet-workshop`). Agent: mô tả của `GET /agents`; người: vị trí (`position`) trong danh bạ. Không có thì chuỗi rỗng
 * (nơi dùng hiện tên hiển thị).
 */
export function useRefDescription(): (ref: string) => string {
  const { members, agents } = useDirectory();
  const agentDescriptions = useMemo(() => new Map(agents.map((agent) => [agent.agent_id, agent.description])), [agents]);
  return useCallback((ref: string) => {
    const agent = agentDescriptions.get(ref);
    if (agent) return agent.trim();
    const member = members.get(ref);
    if (!member) return '';
    return (member.kind === 'agent' ? member.responsibilities : member.position)?.trim() ?? '';
  }, [members, agentDescriptions]);
}

/**
 * `(text) => text` thay id agent/member nằm trong văn bản (ví dụ tiêu đề phiếu "Kế hoạch của gsm-quan-ly-doi-xe: …" do
 * platform dựng, dòng thông báo) bằng tên hiển thị của danh bạ; id lạ giữ nguyên.
 */
export function useHumanizeRefs(): (text: string) => string {
  const { members, agents } = useDirectory();
  const names = useMemo(() => {
    const map = new Map<string, string>();
    agents.forEach((agent) => map.set(agent.agent_id, agent.name));
    members.forEach((member, id) => map.set(id, member.display_name));
    return map;
  }, [members, agents]);
  return useCallback((text: string) => replaceRefs(text, names), [names]);
}

export const RefAvatar: React.FC<{
  refId: string;
  size?: 'tiny' | 'md' | 'large';
  className?: string;
  /** `null`: không đặt title, dùng khi phần tử bọc ngoài đã có title (tránh hai tooltip khác nhau trong một chip). */
  title?: string | null;
}> = ({ refId, size = 'md', className = '', title }) => {
  const { initials, tone, label } = useRefDisplay()(refId);
  const sizeClass = size === 'md' ? '' : size;
  return (
    <span className={`avatar ${sizeClass} ${tone} ${className}`.trim()} title={title === null ? undefined : (title ?? label)}>
      {initials}
    </span>
  );
};

/** Avatar + tên của một ref; dùng trong bảng/Inspector. */
export const RefName: React.FC<{ refId: string; className?: string }> = ({ refId, className = '' }) => {
  const { label } = useRefDisplay()(refId);
  // Một tooltip cho cả chip: tên kèm id (avatar không đặt title riêng).
  const title = label && label !== refId ? `${label} (${refId})` : refId;
  return (
    // max-w-full: không có giới hạn này thì `truncate` của tên không cắt được, tên tràn sang ô/cột bên cạnh.
    <span className={`inline-flex min-w-0 max-w-full items-center gap-1.5 ${className}`} title={title}>
      <RefAvatar refId={refId} size="tiny" title={null} />
      <span className="truncate">{label}</span>
    </span>
  );
};
