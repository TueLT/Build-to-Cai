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
import { useApiResource } from './useApiResource';

export interface AgentOption {
  agent_id: string;
  name: string;
  description: string;
  delegation_role: AgentSummary['delegation_role'];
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
    return page.items.map(({ agent_id, name, description, delegation_role }) => ({
      agent_id, name, description, delegation_role,
    }));
  } catch (cause) {
    if (!(cause instanceof ApiError) || cause.kind !== 'forbidden') throw cause;
    const page = await listMembers({ devUser, signal, kind: 'agent' });
    return page.items.map((member) => ({
      agent_id: member.member_id, name: member.display_name, description: member.position,
      delegation_role: member.agent?.delegation_role ?? 'specialist',
    }));
  }
}

/** Agent đích mặc định: coordinator đầu tiên (theo agent_id), không có thì agent đầu tiên. */
export function defaultTargetAgent(agents: AgentOption[]): string {
  return (agents.find((agent) => agent.delegation_role === 'coordinator') ?? agents[0])?.agent_id ?? '';
}

export function useDirectoryResource(devUser: string): Directory {
  const members = useApiResource((signal) => listMembers({ devUser, signal }), [devUser]);
  const agents = useApiResource((signal) => loadAgentOptions(devUser, signal), [devUser]);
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
