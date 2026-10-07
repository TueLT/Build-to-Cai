/**
 * Agent đã ghim của người dùng (Spec 040): agent ghim đứng đầu danh sách agent ở sidebar và thành chip chọn nhanh khi mở
 * hội thoại mới. Lưu trên server theo tài khoản (`GET/PUT /agent-pins`), dùng được trên mọi máy; tối đa `maxPins` agent.
 * Server chỉ trả agent người dùng còn `agent.execute` (agent mất quyền tự bị bỏ khỏi danh sách).
 *
 * Một trạng thái dùng chung cho cả workspace: `App` dựng bằng `usePinnedAgentsState` và đưa qua `PinnedAgentsContext`,
 * nên ghim ở sidebar thì màn hội thoại thấy ngay và ngược lại. Bấm ghim/bỏ ghim cập nhật ngay trên màn hình rồi mới lưu;
 * lưu lỗi thì quay về danh sách của server và báo lỗi.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, getAgentPins, saveAgentPins } from './client';
import { useApiResource } from './useApiResource';

const DEFAULT_MAX_PINS = 5;
// Bản trước lưu ghim trong localStorage theo khóa này; dọn đi để không còn dữ liệu cũ trong trình duyệt.
const legacyStorageKey = (devUser: string) => `cai.pinnedAgents.${devUser}`;

export interface PinnedAgents {
  pins: string[];
  maxPins: number;
  isFull: boolean;
  saving: boolean;
  error: ApiError | null;
  togglePin: (agentId: string) => Promise<void>;
  /** Ghim `agentId` (hoặc dời nếu đã ghim) vào vị trí `index` trong danh sách ghim; vượt trần thì bỏ qua. */
  pinAt: (agentId: string, index: number) => Promise<void>;
  isPinned: (agentId: string) => boolean;
}

/** Ngoài provider (test component lẻ): không có ghim, bấm ghim không làm gì. */
const NO_PINS: PinnedAgents = {
  pins: [], maxPins: DEFAULT_MAX_PINS, isFull: false, saving: false, error: null,
  togglePin: async () => {}, pinAt: async () => {}, isPinned: () => false,
};

export const PinnedAgentsContext = createContext<PinnedAgents>(NO_PINS);
export const usePinnedAgents = () => useContext(PinnedAgentsContext);

export function usePinnedAgentsState(devUser: string): PinnedAgents {
  const resource = useApiResource((signal) => getAgentPins({ devUser, signal }), [devUser], undefined,
    `agent-pins:${devUser}`);
  // Danh sách vừa bấm (chờ/đã lưu); null = dùng bản của server.
  const [local, setLocal] = useState<string[] | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [saving, setSaving] = useState(false);
  const latest = useRef(0);

  useEffect(() => {
    try { window.localStorage.removeItem(legacyStorageKey(devUser)); } catch { /* storage bị chặn: không có gì để dọn */ }
  }, [devUser]);

  const pins = useMemo(() => local ?? resource.data?.agent_ids ?? [], [local, resource.data]);
  const maxPins = resource.data?.max_pins ?? DEFAULT_MAX_PINS;
  const { reload } = resource;
  // Bấm liên tiếp: danh sách mới tính từ bản mới nhất (ref, không chờ render) và các lần lưu chạy NỐI TIẾP; lần lưu đã có
  // lần bấm mới hơn thì bỏ qua. Gửi song song thì server có thể nhận PUT cũ sau PUT mới và ghi đè mất lần bấm cuối.
  const pinsRef = useRef(pins);
  pinsRef.current = pins;
  const queue = useRef<Promise<void>>(Promise.resolve());

  const commit = useCallback((next: string[]) => {
    if (next.length > maxPins) return Promise.resolve();
    const call = ++latest.current;
    pinsRef.current = next;
    setLocal(next);
    setError(null);
    setSaving(true);
    queue.current = queue.current.then(async () => {
      if (call !== latest.current) return;
      try {
        const saved = await saveAgentPins(next, { devUser });
        if (call !== latest.current) return;
        pinsRef.current = saved.agent_ids;
        setLocal(saved.agent_ids);
      } catch (cause) {
        if (call !== latest.current) return;
        setLocal(null);
        setError(cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) }));
        reload();
      } finally {
        if (call === latest.current) setSaving(false);
      }
    });
    return queue.current;
  }, [maxPins, devUser, reload]);

  const togglePin = useCallback((agentId: string) => {
    const current = pinsRef.current;
    return commit(current.includes(agentId) ? current.filter((id) => id !== agentId) : [...current, agentId]);
  }, [commit]);

  const pinAt = useCallback((agentId: string, index: number) => {
    const rest = pinsRef.current.filter((id) => id !== agentId);
    rest.splice(Math.max(0, Math.min(index, rest.length)), 0, agentId);
    return commit(rest);
  }, [commit]);

  return useMemo(() => ({
    pins, maxPins, isFull: pins.length >= maxPins, saving, error, togglePin, pinAt,
    isPinned: (agentId: string) => pins.includes(agentId),
  }), [pins, maxPins, saving, error, togglePin, pinAt]);
}
