/**
 * Agent tắt thông báo ngoài app (Spec 168 §6, AC-5): người dùng tắt push và email từ một agent ồn mà không mất thông báo
 * trong chuông. Lưu trên server theo tài khoản (`GET/PUT /muted-agents`).
 *
 * Bấm tắt/bật cập nhật ngay trên màn hình rồi mới lưu (các lần lưu chạy nối tiếp); lưu lỗi thì quay về bản của server.
 * Hồ sơ agent và Cài đặt › Thông báo dùng chung một bản đọc (khóa cache `muted-agents:<user>`).
 */
import { useCallback, useMemo, useRef, useState } from 'react';
import { asApiError, ApiError, getMutedAgents, saveMutedAgents } from './client';
import { useApiResource } from './useApiResource';

export interface MutedAgents {
  muted: string[];
  loading: boolean;
  /** Đọc danh sách lỗi (chưa có gì để hiện). */
  loadError: ApiError | null;
  /** Lưu lỗi (đã quay về bản của server). */
  error: ApiError | null;
  isMuted: (agentId: string) => boolean;
  setMuted: (agentId: string, muted: boolean) => Promise<void>;
}

export function useMutedAgents(devUser: string): MutedAgents {
  const resource = useApiResource((signal) => getMutedAgents({ devUser, signal }), [devUser], undefined,
    `muted-agents:${devUser}`);
  const [local, setLocal] = useState<string[] | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const muted = useMemo(() => local ?? resource.data?.agent_ids ?? [], [local, resource.data]);
  const mutedRef = useRef(muted);
  mutedRef.current = muted;
  const latest = useRef(0);
  const queue = useRef<Promise<void>>(Promise.resolve());
  const { reload } = resource;

  const setMuted = useCallback((agentId: string, on: boolean) => {
    const current = mutedRef.current;
    if (current.includes(agentId) === on) return Promise.resolve();
    const next = on ? [...current, agentId] : current.filter((id) => id !== agentId);
    const call = ++latest.current;
    mutedRef.current = next;
    setLocal(next);
    setError(null);
    queue.current = queue.current.then(async () => {
      if (call !== latest.current) return;
      try {
        const saved = await saveMutedAgents(next, { devUser });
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

  return useMemo(() => ({
    muted, loading: resource.loading && !resource.data, loadError: resource.data ? null : resource.error, error,
    isMuted: (agentId: string) => muted.includes(agentId), setMuted,
  }), [muted, resource.loading, resource.data, resource.error, error, setMuted]);
}
