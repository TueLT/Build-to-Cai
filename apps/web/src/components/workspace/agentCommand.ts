import type { AgentConfigurationView, CreateConfigurationRevisionCommand } from '../../api/client';
import { budgetOf } from './AgentTuningFields';

/** Body lưu cấu hình agent dựng từ bản đang áp dụng; form sửa và form gửi yêu cầu cùng dùng để so "đã đổi chưa". */
export function agentCommand(view: AgentConfigurationView): CreateConfigurationRevisionCommand {
  const base: CreateConfigurationRevisionCommand = { expected_version: view.version, name: view.name,
    description: view.description, role: view.role, instructions: view.instructions, model_ref: view.model_ref,
    delegate_agent_ids: [...view.delegate_agent_ids],
    skill_ids: [...view.skill_ids], tool_ids: [...view.tool_ids],
    // Spec 054 §8: luôn gửi (null = theo model trong catalog). Spec 058 §11: trần riêng của agent (null = trần chung).
    reasoning_effort: view.reasoning_effort ?? null, budget: budgetOf(view.budget) };
  // Spec 039: chỉ gửi phạm vi khi Template có phạm vi sửa được cho agent (không có thì body như trước).
  const options = view.scope_options ?? [];
  if (!options.length) return base;
  const scopes: Record<string, { read: string[]; write: string[] }> = {};
  for (const option of options) {
    const current = view.connector_scopes?.[option.connector_id];
    if (current) scopes[option.connector_id] = { read: [...(current.read ?? [])], write: [...(current.write ?? [])] };
  }
  return { ...base, connector_scopes: scopes };
}
