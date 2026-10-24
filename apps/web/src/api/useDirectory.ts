/**
 * Danh bạ dùng chung trong workspace: member của org (`GET /members`) và agent đích
 * (`GET /agents`). Chỉ để hiển thị tên/avatar và chọn agent; mọi quyết định quyền vẫn ở backend.
 *
 * `GET /agents` thuộc config editor nên cần `agent.read`; người không có quyền này nhận 403
 * và danh sách agent đích lấy từ danh bạ (`GET /members?kind=agent`), vẫn là dữ liệu thật.
 */
import { createContext, useContext, useMemo } from 'react';
import {
  ApiError, listAllAgents, listMembers, type AgentSummary, type MemberView,
} from './client';
import { assignAgentMascotColors } from '../lib/agentMascotColor';
import { useApiResource } from './useApiResource';

export interface AgentOption {
  agent_id: string;
  name: string;
  description: string;
  /** Màu mascot admin đã chọn trong Template; thiếu = tự gán. */
  mascot_color?: AgentSummary['mascot_color'];
  /** Viewer chạy được agent (`agent.execute`, sửa đổi 12/10/2026 — F9); thiếu (danh bạ dự phòng) = không biết. */
  can_execute?: boolean;
  /** Agent bind `template_update` (trợ lý quản trị, Spec 065): web hiện nút "Hỏi trợ lý" trên màn Quản trị cho agent này. */
  administers_template?: boolean;
  /** Spec 140 §1 (ON-8): việc gợi ý khai trong Template; thiếu (danh bạ dự phòng) = không có. */
  starters?: string[];
  /** Skill agent đang bind: gợi ý dự phòng khi Template không khai `starters`. */
  skills?: AgentSummary['skills'];
}

/** Agent viewer chạy được (thanh bên, mặc định "Giao cho"); không biết quyền (danh bạ dự phòng) thì giữ cả danh sách. */
export function runnableAgents(agents: AgentOption[]): AgentOption[] {
  return agents.filter((agent) => agent.can_execute !== false);
}

/**
 * Viewer chưa chạy được agent nào: danh sách agent đã tải xong, không lỗi, và mọi agent đều `can_execute: false` (hoặc org
 * không có agent). Thường là tài khoản chưa được gắn vào role nào (chưa onboard): UI hiện lời nhắn "chưa được cấp quyền"
 * thay cho lỗi 403 kỹ thuật và không gợi ý agent để giao việc. Danh bạ dự phòng (không có `can_execute`) không tính.
 */
export function hasNoAgentAccess({ agents, agentsLoading, agentsError }: Pick<Directory, 'agents' | 'agentsLoading' | 'agentsError'>): boolean {
  return !agentsLoading && !agentsError && agents.every((agent) => agent.can_execute === false);
}

export interface Directory {
  members: Map<string, MemberView>;
  membersError: ApiError | null;
  agents: AgentOption[];
  agentsLoading: boolean;
  agentsError: ApiError | null;
  reload: () => void;
}

export const EMPTY_DIRECTORY: Directory = {
  members: new Map(), membersError: null, agents: [], agentsLoading: false, agentsError: null, reload: () => {},
};

export const DirectoryContext = createContext<Directory>(EMPTY_DIRECTORY);
export const useDirectory = () => useContext(DirectoryContext);

async function loadAgentOptions(devUser: string, signal: AbortSignal): Promise<AgentOption[]> {
  try {
    const page = await listAllAgents({ devUser, signal, first: true });
    return page.items.map(({ agent_id, name, description, mascot_color, can_execute, administers_template, starters, skills }) => ({
      agent_id, name, description, mascot_color, can_execute, administers_template, starters, skills }));
  } catch (cause) {
    if (!(cause instanceof ApiError) || cause.kind !== 'forbidden') throw cause;
    const page = await listMembers({ devUser, signal, kind: 'agent', first: true });
    return page.items.map((member) => ({
      agent_id: member.member_id, name: member.display_name, description: member.position,
    }));
  }
}

const lastTargetKey = (devUser: string) => `cai.lastTargetAgent.${devUser}`;

/** Agent người dùng gửi việc gần nhất (theo trình duyệt, chỉ là tiện ích; storage bị chặn thì như chưa có). */
export function readLastTargetAgent(devUser: string): string | null {
  try { return window.localStorage.getItem(lastTargetKey(devUser)); } catch { return null; }
}

export function rememberTargetAgent(devUser: string, agentId: string): void {
  try { window.localStorage.setItem(lastTargetKey(devUser), agentId); } catch { /* chỉ là tiện ích */ }
}

/**
 * Agent đích mặc định (ô "Giao cho" và hội thoại mới), theo thứ tự: agent gửi việc gần nhất, agent ghim đầu tiên (Spec
 * 040), agent đỉnh tuyến báo cáo có agent khác báo cáo cho nó (agent điều phối), agent đỉnh tuyến báo cáo bất kỳ, rồi
 * agent đầu tiên. Agent phải còn trong danh sách được gọi. Agent đỉnh không có ai báo cáo (ví dụ agent cảnh báo chạy
 * theo lịch) không được ưu tiên hơn agent điều phối dù đứng trước theo agent_id. Chỉ chọn trong các agent viewer chạy được
 * (`can_execute`, F9 — admin mặc định là trợ lý quản trị, không phải A01); không có agent nào chạy được thì như trước.
 */
export function defaultTargetAgent(
  all: AgentOption[],
  members: Map<string, MemberView> = new Map(),
  preferred: { lastUsed?: string | null; pins?: readonly string[] } = {},
): string {
  const runnable = runnableAgents(all);
  const agents = runnable.length ? runnable : all;
  const available = (id: string | null | undefined): id is string => !!id && agents.some((agent) => agent.agent_id === id);
  if (available(preferred.lastUsed)) return preferred.lastUsed;
  const pinned = preferred.pins?.find(available);
  if (pinned) return pinned;
  const roots = agents.filter((agent) => members.has(agent.agent_id) && !members.get(agent.agent_id)?.reports_to);
  const leads = new Set([...members.values()].map((member) => member.reports_to).filter(Boolean));
  return (roots.find((agent) => leads.has(agent.agent_id)) ?? roots[0] ?? agents[0])?.agent_id ?? '';
}

export function useDirectoryResource(devUser: string): Directory {
  // Danh bạ (tên, màu mascot) cần để vẽ hội thoại: không chờ `holdOtherReads`.
  const members = useApiResource((signal) => listMembers({ devUser, signal, first: true }), [devUser], undefined,
    `directory:members:${devUser}`);
  const agents = useApiResource((signal) => loadAgentOptions(devUser, signal), [devUser], undefined, `directory:agents:${devUser}`);
  const memberMap = useMemo(
    () => new Map((members.data?.items ?? []).map((member) => [member.member_id, member])),
    [members.data]
  );
  const { reload: reloadMembers } = members;
  const { reload: reloadAgents } = agents;
  // Gán màu mascot không trùng cho cả danh bạ trước khi các màn con render.
  assignAgentMascotColors((agents.data ?? []).map((agent) => agent.agent_id),
    Object.fromEntries((agents.data ?? []).map((agent) => [agent.agent_id, agent.mascot_color])));
  return useMemo(() => ({
    members: memberMap,
    membersError: members.error,
    agents: agents.data ?? [],
    agentsLoading: agents.loading,
    agentsError: agents.error,
    reload: () => { reloadMembers(); reloadAgents(); },
  }), [memberMap, members.error, agents.data, agents.loading, agents.error, reloadMembers, reloadAgents]);
}
