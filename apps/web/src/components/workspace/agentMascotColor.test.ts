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
