import { describe, expect, it } from 'vitest';
import { agentSuggestions } from './agentStarters';

const AGENT = { agent_id: 'helper', name: 'Trợ lý', description: 'Giúp việc kho' };

describe('agentSuggestions (Spec 140 D2)', () => {
  it('việc Template khai trước, tối đa 4', () => {
    const starters = ['Một', 'Hai', 'Ba', 'Bốn', 'Năm'];
    const skills = [{ skill_id: 'stock-review', name: 'Rà soát kho', description: 'Khi cần rà soát' }];
    expect(agentSuggestions({ ...AGENT, starters, skills }).map((item) => item.text)).toEqual(['Một', 'Hai', 'Ba', 'Bốn']);
  });

  it('Template không khai: skill đang bind, điền sẵn lệnh /skill', () => {
    const skills = [{ skill_id: 'stock-review', name: 'Rà soát kho', description: 'Khi cần rà soát' }];
    expect(agentSuggestions({ ...AGENT, starters: [], skills })).toEqual([
      { key: 'skill-stock-review', label: 'Rà soát kho', text: '/stock-review ', hint: 'Khi cần rà soát' }]);
  });

  it('không có gì (hoặc danh bạ dự phòng) thì không gợi ý', () => {
    expect(agentSuggestions(AGENT)).toEqual([]);
    expect(agentSuggestions(undefined)).toEqual([]);
  });
});
