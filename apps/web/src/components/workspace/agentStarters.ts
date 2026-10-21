import type { AgentOption } from '../../api/useDirectory';

/** Số gợi ý tối đa hiện cùng lúc (Spec 140 §1). */
export const MAX_SUGGESTIONS = 4;

export interface AgentSuggestion {
  key: string;
  /** Chữ trên nút. */
  label: string;
  /** Chữ điền vào ô nhập khi bấm (không gửi ngay). */
  text: string;
  /** Mô tả ngắn (skill) cho tooltip; câu gợi ý của Template thì không có. */
  hint?: string;
}

/**
 * Gợi ý bắt đầu với một agent (Spec 140 D2, ON-4, ON-8): việc Template khai (`starters`) trước; Template không khai thì
 * skill agent đang bind (điền sẵn `/skill_id ` như menu "/"); không có gì thì không gợi ý. Không gọi model.
 */
export function agentSuggestions(agent: AgentOption | undefined, limit = MAX_SUGGESTIONS): AgentSuggestion[] {
  if (!agent) return [];
  const starters = agent.starters ?? [];
  if (starters.length) {
    return starters.slice(0, limit).map((text, index) => ({ key: `starter-${index}`, label: text, text }));
  }
  return (agent.skills ?? []).slice(0, limit).map((skill) => ({
    key: `skill-${skill.skill_id}`, label: skill.name, text: `/${skill.skill_id} `, hint: skill.description,
  }));
}
