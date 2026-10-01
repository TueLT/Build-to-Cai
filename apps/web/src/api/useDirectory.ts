/**
 * Danh bạ dùng chung trong workspace: member của org (`GET /members`) và agent đích
 * (`GET /agents`). Chỉ để hiển thị tên/avatar và chọn agent; mọi quyết định quyền vẫn ở backend.
 *
 * `GET /agents` thuộc config editor nên môi trường `production` trả 403 `demo_configuration_only`;
 * khi đó danh sách agent đích lấy từ danh bạ (`GET /members?kind=agent`), vẫn là dữ liệu thật.
 */
import { createContext, useContext, useMemo } from 'react';
import {
  ApiError, listAllAgents, listMembers, type MemberView,
} from './client';
import { useApiResource } from './useApiResource';

export interface AgentOption {
  agent_id: string;
  name: string;
  description: string;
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
    return page.items.map(({ agent_id, name, description }) => ({ agent_id, name, description }));
  } catch (cause) {
    if (!(cause instanceof ApiError) || cause.kind !== 'forbidden') throw cause;
    const page = await listMembers({ devUser, signal, kind: 'agent' });
    return page.items.map((member) => ({
      agent_id: member.member_id, name: member.display_name, description: member.position,
    }));
  }
}

/**
 * Agent đích mặc định: agent đầu tiên (theo agent_id) không báo cáo cho ai trong danh bạ (đỉnh tuyến báo cáo),
 * không có thì agent đầu tiên. Graph hợp nhất (Spec 015) không còn vai coordinator/specialist.
 */
export function defaultTargetAgent(agents: AgentOption[], members: Map<string, MemberView> = new Map()): string {
  return (agents.find((agent) => members.has(agent.agent_id) && !members.get(agent.agent_id)?.reports_to)
    ?? agents[0])?.agent_id ?? '';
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
  return useMemo(() => ({
    members: memberMap,
    membersError: members.error,
    agents: agents.data ?? [],
    agentsLoading: agents.loading,
    agentsError: agents.error,
    reload: () => { reloadMembers(); reloadAgents(); },
  }), [memberMap, members.error, agents.data, agents.loading, agents.error, reloadMembers, reloadAgents]);
}
