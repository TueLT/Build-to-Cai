/** Registry agent (listAgents) + cấu hình coordinator → quan hệ cha/con thật giữa các agent. */
import { useEffect, useState } from 'react';
import {
  ApiError,
  getAgentConfiguration,
  listAgents,
  type AgentConfigurationView,
  type AgentSummary,
} from './client';

export interface AgentHierarchy {
  agents: AgentSummary[];
  /** agent_id → coordinator giao việc cho agent đó (từ delegate_agent_ids). */
  parentOf: Record<string, string>;
  /** Cấu hình đã đọc được của các coordinator, theo agent_id. */
  configs: Record<string, AgentConfigurationView>;
  error: ApiError | null;
  loading: boolean;
  reload: () => void;
}

export function useAgentHierarchy(devUser: string): AgentHierarchy {
  const [agents, setAgents] = useState<AgentSummary[]>([]);
  const [configs, setConfigs] = useState<Record<string, AgentConfigurationView>>({});
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    setLoading(true); setError(null);
    void (async () => {
      const items: AgentSummary[] = [];
      let cursor: string | undefined;
      do {
        const page = await listAgents({ devUser, signal: controller.signal }, cursor);
        items.push(...page.items); cursor = page.next_cursor ?? undefined;
      } while (cursor);
      // Không đọc được cấu hình coordinator nào thì agent con của nó hiện thành gốc riêng.
      const results = await Promise.allSettled(items
        .filter((agent) => agent.delegation_role === 'coordinator')
        .map((agent) => getAgentConfiguration(agent.agent_id, { devUser, signal: controller.signal })));
      if (!active) return;
      setAgents(items);
      setConfigs(Object.fromEntries(results.flatMap((result) =>
        result.status === 'fulfilled' ? [[result.value.agent_id, result.value]] : [])));
    })()
      .catch((cause) => { if (active) setError(cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) })); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; controller.abort(); };
  }, [devUser, attempt]);

  const parentOf: Record<string, string> = {};
  for (const config of Object.values(configs)) {
    for (const child of config.delegate_agent_ids) parentOf[child] ??= config.agent_id;
  }
  return { agents, parentOf, configs, error, loading, reload: () => setAttempt((value) => value + 1) };
}
