import { useEffect, useMemo, useState } from 'react';
import { useVisibleRevision } from '../lib/pageVisibility';
import { getAgentActivity, POLL_INTERVAL_MS, type AgentActivityItem } from './client';
import { useApiResource } from './useApiResource';
import { useStreamUpdates } from './useWorkspaceStream';

/** Gom các tín hiệu hoạt động dồn dập (bước chạy, giao việc) thành một lần đọc lại. */
const ACTIVITY_REFRESH_MS = 1500;

/**
 * Trạng thái làm việc của agent theo run của chính viewer (`GET /agent-activity`, apps/web/AGENT.md §9.12).
 *
 * Đọc lại khi stream có event bền (`revision`) và khi có tín hiệu dòng hoạt động: run con bắt đầu chỉ phát event hoạt
 * động (`assignment.dispatched`, `run.step_*`), không tăng `revision`, nên nếu chỉ theo `revision` thì agent con không
 * bao giờ chuyển sang "đang làm". Stream lỗi thì đọc định kỳ.
 */
export function useAgentActivity(devUser: string): ReadonlyMap<string, AgentActivityItem> {
  const stream = useStreamUpdates();
  // Tab trình duyệt ẩn: không đọc lại theo event; hiện lại thì đọc bù một lần.
  const liveRevision = useVisibleRevision(stream.revision);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const unsubscribe = stream.subscribeActivity(() => {
      if (timer !== undefined) return;
      timer = setTimeout(() => { timer = undefined; setTick((value) => value + 1); }, ACTIVITY_REFRESH_MS);
    });
    return () => { unsubscribe(); if (timer !== undefined) clearTimeout(timer); };
  }, [stream]);
  const resource = useApiResource(
    (signal) => getAgentActivity({ devUser, signal }),
    [devUser, liveRevision, tick],
    stream.status === 'fallback' ? POLL_INTERVAL_MS : undefined,
    `agent-activity:${devUser}`,
  );
  return useMemo(() => new Map((resource.data?.items ?? []).map((item) => [item.agent_id, item])), [resource.data]);
}
