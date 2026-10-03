/** Spec 055 §4 (slice 2): việc của agent mà viewer điều hướng/dừng được, và đích của "Áp dụng". Chỉ requester điều khiển
 * việc của mình (Q10.3); backend kiểm lại quyền. */
import type { Message, RequestView, RunView } from '../../api/client';
import { TERMINAL_RUN_STATUSES } from './apiLabels';

export interface SteerTarget {
  request: RequestView;
  run: RunView;
  /** 0 = run gốc của request; 1 = việc agent gốc giao; … */
  depth: number;
}

const AGENT_REF = 'agent:';
const GUIDANCE_ID = /^msg:.+:guidance:\d+$/;

/** Run chưa kết thúc trong cây của các request active do viewer gửi: gốc trước, con theo thứ tự giao. */
export function ownActiveRuns(requests: RequestView[], runs: Record<string, RunView>, viewerId: string): SteerTarget[] {
  const targets: SteerTarget[] = [];
  for (const request of requests) {
    if (request.status !== 'active' || request.requester_id !== viewerId || !request.run_id) continue;
    const seen = new Set<string>();
    const walk = (runId: string, depth: number) => {
      const run = runs[runId];
      if (!run || seen.has(runId)) return;
      seen.add(runId);
      if (!TERMINAL_RUN_STATUSES.includes(run.status)) targets.push({ request, run, depth });
      for (const child of run.child_refs) walk(child, depth + 1);
    };
    walk(request.run_id, 0);
  }
  return targets;
}

/** Agent được @ trong tin (`addressed_to` = `agent:<id>`). */
export function mentionedAgents(message: Message): string[] {
  return (message.addressed_to ?? []).filter((ref) => ref.startsWith(AGENT_REF)).map((ref) => ref.slice(AGENT_REF.length));
}

/** Tin chỉ dẫn (`msg:<run>:guidance:<n>`) → agent được điều hướng; null với tin khác. */
export function guidanceAgent(message: Message): string | null {
  if (!GUIDANCE_ID.test(message.message_id)) return null;
  return mentionedAgents(message)[0] ?? null;
}

/** "Áp dụng" (Q10.3): tin của NGƯỜI KHÁC (không phải agent) nhắc một agent đang làm việc cho viewer → việc sâu nhất của
 * agent đó; tin đã được áp dụng (có chỉ dẫn mang `source_message_id`) hoặc không có đích → undefined. */
export function applyTarget(message: Message, history: Message[], requests: RequestView[], runs: Record<string, RunView>,
  viewerId: string, agentIds: ReadonlySet<string>): SteerTarget | undefined {
  if (message.author_ref === viewerId || agentIds.has(message.author_ref) || !message.text) return undefined;
  if (GUIDANCE_ID.test(message.message_id)) return undefined;
  const agents = mentionedAgents(message);
  if (!agents.length) return undefined;
  if (history.some((item) => item.source_message_id === message.message_id)) return undefined;
  return ownActiveRuns(requests, runs, viewerId)
    .filter((target) => agents.includes(target.run.agent_ref))
    .sort((a, b) => b.depth - a.depth)[0];
}
