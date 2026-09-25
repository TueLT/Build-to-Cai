/** Dữ liệu tổng hợp cho unit test FE; ID theo người mẫu trong people file local, không phải dữ liệu thật. */
import React from 'react';
import type { MemberView, TaskView } from '../api/client';
import { DirectoryContext, EMPTY_DIRECTORY, type AgentOption, type Directory } from '../api/useDirectory';

export const MANAGER = 'user-sample-manager';
export const REVIEWER = 'user-sample-reviewer-1';

export function member(overrides: Partial<MemberView> & Pick<MemberView, 'member_id'>): MemberView {
  return {
    kind: 'user', display_name: overrides.member_id, position: 'Vị trí mẫu', responsibilities: 'Trách nhiệm mẫu',
    role_ids: [], reports_to: null, supervisor_ref: null, availability: 'available', agent: null, ...overrides,
  };
}

export function task(overrides: Partial<TaskView> & Pick<TaskView, 'task_id'>): TaskView {
  return {
    assignee_kind: 'user', assignee_ref: REVIEWER, requester_ref: MANAGER, objective: `Mục tiêu ${overrides.task_id}`,
    status: 'open', version: 1, conversation_id: null, human_result: null, result_ref: null, source_run_id: null,
    source_task_id: null, ...overrides,
  };
}

export const MEMBERS: MemberView[] = [
  member({ member_id: MANAGER, display_name: 'Trưởng vận hành kho (mẫu)', role_ids: ['ops-manager'], reports_to: 'user-sample-director' }),
  member({ member_id: REVIEWER, display_name: 'Chuyên viên rà soát 1 (mẫu)', role_ids: ['reviewer'], reports_to: MANAGER }),
  member({ member_id: 'user-sample-reviewer-2', display_name: 'Chuyên viên rà soát 2 (mẫu)', role_ids: ['reviewer'],
    reports_to: MANAGER, availability: 'unavailable' }),
  member({ member_id: 'sample-orchestrator', kind: 'agent', display_name: 'Điều phối mẫu', supervisor_ref: MANAGER }),
];

export const AGENTS: AgentOption[] = [
  { agent_id: 'sample-orchestrator', name: 'Điều phối mẫu', description: 'Điều phối', delegation_role: 'coordinator' },
  { agent_id: 'stock-analyst', name: 'Phân tích mẫu', description: 'Phân tích', delegation_role: 'specialist' },
];

export function directoryValue(overrides: Partial<Directory> = {}): Directory {
  return { ...EMPTY_DIRECTORY, members: new Map(MEMBERS.map((item) => [item.member_id, item])), agents: AGENTS, ...overrides };
}

export function WithDirectory({ children, value }: { children: React.ReactNode; value?: Directory }) {
  return <DirectoryContext.Provider value={value ?? directoryValue()}>{children}</DirectoryContext.Provider>;
}
