import { describe, expect, it } from 'vitest';
import { agentMascotColor } from './MultiAgentArchitectureDiagram';

describe('agentMascotColor', () => {
  it('màu theo agent_id, không theo vị trí: thêm/bớt agent khác không đổi màu của một agent', () => {
    const before = ['sample-orchestrator', 'stock-analyst'].map(agentMascotColor);
    const after = ['new-agent', 'sample-orchestrator', 'stock-analyst'].map(agentMascotColor).slice(1);
    expect(after).toEqual(before);
    expect(['blue', 'purple', 'green', 'yellow', 'red']).toContain(agentMascotColor('sample-orchestrator'));
  });
});

describe('assignAgentMascotColors', () => {
  it('gán màu khác nhau cho các agent của Template Green SM (băm thuần trùng A02/A03)', async () => {
    const { assignAgentMascotColors } = await import('../../lib/agentMascotColor');
    const ids = ['gsm-quan-ly-doi-xe', 'gsm-tinh-trang-xe', 'gsm-ha-tang-sac', 'gsm-nhu-cau-khu-vuc', 'gsm-noti-bot'];
    assignAgentMascotColors(ids);
    expect(new Set(ids.map(agentMascotColor)).size).toBe(5);
    assignAgentMascotColors([...ids].reverse());
    expect(new Set(ids.map(agentMascotColor)).size).toBe(5);
  });
});
