/**
 * Danh bạ dùng chung trong workspace: member của org (`GET /members`) và agent đích
 * (`GET /agents`). Chỉ để hiển thị tên/avatar và chọn agent; mọi quyết định quyền vẫn ở backend.
 *
 * `GET /agents` thuộc config editor nên môi trường `production` trả 403 `demo_configuration_only`;
 * khi đó danh sách agent đích lấy từ danh bạ (`GET /members?kind=agent`), vẫn là dữ liệu thật.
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
    const page = await listAllAgents({ devUser, signal });
    return page.items.map(({ agent_id, name, description, mascot_color }) => ({ agent_id, name, description, mascot_color }));
  } catch (cause) {
    if (!(cause instanceof ApiError) || cause.kind !== 'forbidden') throw cause;
    const page = await listMembers({ devUser, signal, kind: 'agent' });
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
 * theo lịch) không được ưu tiên hơn agent điều phối dù đứng trước theo agent_id.
 */
export function defaultTargetAgent(
  agents: AgentOption[],
  members: Map<string, MemberView> = new Map(),
  preferred: { lastUsed?: string | null; pins?: readonly string[] } = {},
): string {
  const available = (id: string | null | undefined): id is string => !!id && agents.some((agent) => agent.agent_id === id);
  if (available(preferred.lastUsed)) return preferred.lastUsed;
  const pinned = preferred.pins?.find(available);
  if (pinned) return pinned;
  const roots = agents.filter((agent) => members.has(agent.agent_id) && !members.get(agent.agent_id)?.reports_to);
  const leads = new Set([...members.values()].map((member) => member.reports_to).filter(Boolean));
  return (roots.find((agent) => leads.has(agent.agent_id)) ?? roots[0] ?? agents[0])?.agent_id ?? '';
}

export function useDirectoryResource(devUser: string): Directory {
  const members = useApiResource((signal) => listMembers({ devUser, signal }), [devUser], undefined, `directory:members:${devUser}`);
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
