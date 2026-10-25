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
  // Body thay toàn bộ phạm vi: gửi lại mọi mục hiện có, kể cả mục `unrestricted` (Spec 163 §2) của connector chưa ai giới
  // hạn (không nằm trong lựa chọn); server nhận mục giữ nguyên.
  const scopes: Record<string, { read: string[]; write: string[]; unrestricted?: boolean }> = {};
  for (const [connector, current] of Object.entries(view.connector_scopes ?? {})) {
    scopes[connector] = { read: [...(current.read ?? [])], write: [...(current.write ?? [])],
      ...(current.unrestricted ? { unrestricted: true } : {}) };
  }
  return { ...base, connector_scopes: scopes };
}
