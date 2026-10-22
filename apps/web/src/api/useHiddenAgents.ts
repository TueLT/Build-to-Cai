/**
 * Agent ẩn khỏi thanh bên (Spec 140 §6, AG-4): người dùng gọn nhóm "Agent & cuộc trò chuyện" mà không mất agent. Lưu trên
 * server theo tài khoản (`GET/PUT /hidden-agents`), chỉ đổi thanh bên của chính mình.
 *
 * Một trạng thái dùng chung: `App` dựng bằng `useHiddenAgentsState` và đưa qua `HiddenAgentsContext`, như agent ghim. Bấm
 * ẩn/hiện cập nhật ngay trên màn hình rồi mới lưu (các lần lưu chạy nối tiếp); lưu lỗi thì quay về bản của server.
 */
import { createContext, useCallback, useContext, useMemo, useRef, useState } from 'react';
import { asApiError, ApiError, getHiddenAgents, saveHiddenAgents } from './client';
import { useApiResource } from './useApiResource';

export interface HiddenAgents {
  hidden: string[];
  error: ApiError | null;
  isHidden: (agentId: string) => boolean;
  hide: (agentId: string) => Promise<void>;
  show: (agentId: string) => Promise<void>;
}

/** Ngoài provider (test component lẻ): không ẩn agent nào, bấm ẩn không làm gì. */
const NO_HIDDEN: HiddenAgents = { hidden: [], error: null, isHidden: () => false, hide: async () => {}, show: async () => {} };

export const HiddenAgentsContext = createContext<HiddenAgents>(NO_HIDDEN);
export const useHiddenAgents = () => useContext(HiddenAgentsContext);

export function useHiddenAgentsState(devUser: string): HiddenAgents {
  const resource = useApiResource((signal) => getHiddenAgents({ devUser, signal }), [devUser], undefined,
    `hidden-agents:${devUser}`);
  const [local, setLocal] = useState<string[] | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const hidden = useMemo(() => local ?? resource.data?.agent_ids ?? [], [local, resource.data]);
  const hiddenRef = useRef(hidden);
  hiddenRef.current = hidden;
  const latest = useRef(0);
  const queue = useRef<Promise<void>>(Promise.resolve());
  const { reload } = resource;

  const commit = useCallback((next: string[]) => {
    const call = ++latest.current;
    hiddenRef.current = next;
    setLocal(next);
    setError(null);
    queue.current = queue.current.then(async () => {
      if (call !== latest.current) return;
      try {
        const saved = await saveHiddenAgents(next, { devUser });
        if (call === latest.current) setLocal(saved.agent_ids);
      } catch (cause) {
        if (call !== latest.current) return;
        setLocal(null);
        setError(asApiError(cause));
        reload();
      }
    });
    return queue.current;
  }, [devUser, reload]);

  const hide = useCallback((agentId: string) => (hiddenRef.current.includes(agentId)
    ? Promise.resolve() : commit([...hiddenRef.current, agentId])), [commit]);
  const show = useCallback((agentId: string) => commit(hiddenRef.current.filter((id) => id !== agentId)), [commit]);

  return useMemo(() => ({ hidden, error, isHidden: (agentId: string) => hidden.includes(agentId), hide, show }),
    [hidden, error, hide, show]);
}
