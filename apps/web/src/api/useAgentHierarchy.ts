/**
 * Quan hệ cha/con thật giữa các agent của Template hiện hành, cho sơ đồ phân cấp và hồ sơ agent.
 *
 * - Danh sách agent: từ danh bạ (`useDirectory`: `GET /agents`, 403 thì `GET /members?kind=agent`).
 * - Quan hệ giao việc: `delegate_agent_ids` trong cấu hình đang áp dụng của từng coordinator
 *   (`GET /agents/{id}/configuration`). Không đọc được (403: thiếu `agent.read` hoặc môi trường không
 *   mở config editor) thì dùng `delegate_ids` của hồ sơ member khi API trả (`agent.read`); không có
 *   cả hai thì agent hiện thành gốc riêng. Quyền vẫn do backend quyết định, FE chỉ hiển thị cái đọc được.
 */
import { useMemo } from 'react';
import { ApiError, getAgentConfiguration, type AgentConfigurationView } from './client';
import { useApiResource } from './useApiResource';
import { useDirectory, type AgentOption } from './useDirectory';

export interface AgentHierarchy {
  agents: AgentOption[];
  /** agent_id → coordinator giao việc cho agent đó. */
  parentOf: Record<string, string>;
  /** agent_id → danh sách agent được giao việc (chỉ coordinator đọc được quan hệ). */
  delegatesOf: Record<string, string[]>;
  /** Cấu hình đã đọc được của các coordinator, theo agent_id. */
  configs: Record<string, AgentConfigurationView>;
  /** Có coordinator mà viewer không đọc được quan hệ giao việc (403/404). */
  delegationHidden: boolean;
  /** Lỗi đọc danh sách agent; lỗi quyền khi đọc cấu hình từng agent không chặn sơ đồ. */
  error: ApiError | null;
  loading: boolean;
  reload: () => void;
}

async function loadCoordinatorConfigs(ids: string[], devUser: string, signal: AbortSignal) {
  const results = await Promise.allSettled(ids.map((id) => getAgentConfiguration(id, { devUser, signal })));
  const configs: Record<string, AgentConfigurationView> = {};
  results.forEach((result, index) => {
    if (result.status === 'fulfilled') { configs[ids[index]] = result.value; return; }
    const cause: unknown = result.reason;
    // Chỉ bỏ qua lỗi quyền/không thấy; lỗi mạng/server vẫn báo để người dùng thử lại.
    if (!(cause instanceof ApiError) || !['forbidden', 'not_found'].includes(cause.kind)) throw cause;
  });
  return configs;
}

export function useAgentHierarchy(devUser: string): AgentHierarchy {
  const directory = useDirectory();
  // Graph hợp nhất (Spec 015): agent nào cũng có thể giao việc, nên đọc cấu hình của mọi agent viewer đọc được.
  const coordinatorKey = directory.agents
    .map((agent) => agent.agent_id)
    .join('|');
  // Cấu hình cần `agent.read` trên agent đó, cùng kiểm quyền làm `/members` trả `agent`: không có thì không gọi (member
  // không role nhận 403 cho từng agent mỗi lần mở app, Spec 140 §11). Danh bạ member chưa về thì chờ; lỗi thì đọc hết.
  const membersReady = !coordinatorKey || directory.members.size > 0 || directory.membersError !== null;
  const readableKey = !membersReady ? null : coordinatorKey.split('|').filter((id) => id && (directory.membersError
    || directory.members.get(id)?.agent)).join('|');
  const configs = useApiResource(
    (signal) => (readableKey === null ? new Promise<Record<string, AgentConfigurationView>>(() => {})
      : loadCoordinatorConfigs(readableKey ? readableKey.split('|') : [], devUser, signal)),
    [devUser, readableKey], undefined, readableKey === null ? undefined : `agent-configs:${devUser}:${readableKey}`
  );

  return useMemo(() => {
    const readConfigs = configs.data ?? {};
    const delegatesOf: Record<string, string[]> = {};
    let delegationHidden = false;
    for (const id of coordinatorKey ? coordinatorKey.split('|') : []) {
      const delegates = readConfigs[id]?.delegate_agent_ids ?? directory.members.get(id)?.agent?.delegate_ids;
      if (delegates) delegatesOf[id] = [...delegates];
      else delegationHidden = true;
    }
    // Danh bạ fallback (`/members?kind=agent`) không có `agent.read` thì không biết agent nào là
    // coordinator: coi như quan hệ bị ẩn thay vì báo "không có quan hệ".
    if (!coordinatorKey && directory.agents.some((agent) => {
      const entry = directory.members.get(agent.agent_id);
      return entry?.kind === 'agent' && !entry.agent;
    })) delegationHidden = true;
    const parentOf: Record<string, string> = {};
    for (const [parent, children] of Object.entries(delegatesOf)) {
      for (const child of children) parentOf[child] ??= parent;
    }
    return {
      agents: directory.agents,
      parentOf,
      delegatesOf,
      configs: readConfigs,
      delegationHidden: delegationHidden && !configs.loading,
      error: directory.agentsError ?? configs.error,
      loading: directory.agentsLoading || configs.loading,
      reload: () => { directory.reload(); configs.reload(); },
    };
  }, [directory, coordinatorKey, configs.data, configs.loading, configs.error, configs.reload]);
}
