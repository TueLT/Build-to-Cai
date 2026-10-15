import { afterEach, describe, expect, it } from 'vitest';
import { member } from '../test/fixtures';
import { defaultTargetAgent, hasNoAgentAccess, readLastTargetAgent, rememberTargetAgent, type AgentOption } from './useDirectory';

/** Dữ liệu tổng hợp: một agent điều phối có agent con báo cáo, một agent cảnh báo chạy theo lịch (không ai báo cáo). */
const AGENTS: AgentOption[] = [
  { agent_id: 'mau-canh-bao', name: 'Cảnh báo mẫu', description: '' },
  { agent_id: 'mau-chuyen-mon', name: 'Chuyên môn mẫu', description: '' },
  { agent_id: 'mau-dieu-phoi', name: 'Điều phối mẫu', description: '' },
];
const MEMBERS = new Map([
  ['mau-canh-bao', member({ member_id: 'mau-canh-bao', kind: 'agent', reports_to: null })],
  ['mau-chuyen-mon', member({ member_id: 'mau-chuyen-mon', kind: 'agent', reports_to: 'mau-dieu-phoi' })],
  ['mau-dieu-phoi', member({ member_id: 'mau-dieu-phoi', kind: 'agent', reports_to: null })],
]);

describe('defaultTargetAgent', () => {
  afterEach(() => window.localStorage.clear());

  it('ưu tiên agent điều phối (có agent báo cáo) hơn agent đỉnh khác đứng trước theo id (AB-30)', () => {
    expect(defaultTargetAgent(AGENTS, MEMBERS)).toBe('mau-dieu-phoi');
  });

  it('agent gửi việc gần nhất, rồi agent ghim, nếu còn trong danh sách', () => {
    expect(defaultTargetAgent(AGENTS, MEMBERS, { pins: ['mau-khong-con', 'mau-chuyen-mon'] })).toBe('mau-chuyen-mon');
    expect(defaultTargetAgent(AGENTS, MEMBERS, { lastUsed: 'mau-canh-bao', pins: ['mau-chuyen-mon'] })).toBe('mau-canh-bao');
    expect(defaultTargetAgent(AGENTS, MEMBERS, { lastUsed: 'mau-khong-con' })).toBe('mau-dieu-phoi');
  });

  it('không có danh bạ member: agent đầu tiên; không có agent: rỗng', () => {
    expect(defaultTargetAgent(AGENTS)).toBe('mau-canh-bao');
    expect(defaultTargetAgent([])).toBe('');
  });

  it('nhớ agent gửi việc gần nhất theo người dùng', () => {
    expect(readLastTargetAgent('user-a')).toBeNull();
    rememberTargetAgent('user-a', 'mau-chuyen-mon');
    expect(readLastTargetAgent('user-a')).toBe('mau-chuyen-mon');
    expect(readLastTargetAgent('user-b')).toBeNull();
  });
});

describe('defaultTargetAgent — chỉ agent viewer chạy được (sửa đổi 12/10/2026, F9)', () => {
  it('admin không chạy được agent điều phối → mặc định agent chạy được; không biết quyền thì như cũ', () => {
    const agents = AGENTS.map((agent) => ({ ...agent, can_execute: agent.agent_id === 'mau-canh-bao' }));
    expect(defaultTargetAgent(agents, MEMBERS)).toBe('mau-canh-bao');
    expect(defaultTargetAgent(agents, MEMBERS, { lastUsed: 'mau-dieu-phoi' })).toBe('mau-canh-bao');
    expect(defaultTargetAgent(AGENTS, MEMBERS)).toBe('mau-dieu-phoi');
  });
});

describe('hasNoAgentAccess — tài khoản chưa chạy được agent nào (chưa được gắn role)', () => {
  const agent = (agent_id: string, can_execute?: boolean): AgentOption => ({ agent_id, name: agent_id, description: '', can_execute });
  const state = (agents: AgentOption[], extra: { agentsLoading?: boolean; agentsError?: null } = {}) =>
    ({ agents, agentsLoading: false, agentsError: null, ...extra });

  it('mọi agent can_execute=false hoặc org không có agent → chưa có quyền', () => {
    expect(hasNoAgentAccess(state([agent('a01', false), agent('a02', false)]))).toBe(true);
    expect(hasNoAgentAccess(state([]))).toBe(true);
  });

  it('chạy được ít nhất một agent, đang tải, hoặc danh bạ dự phòng (không biết quyền) → không báo', () => {
    expect(hasNoAgentAccess(state([agent('a01', false), agent('pa', true)]))).toBe(false);
    expect(hasNoAgentAccess(state([], { agentsLoading: true }))).toBe(false);
    expect(hasNoAgentAccess(state([agent('a01')]))).toBe(false);
  });
});
