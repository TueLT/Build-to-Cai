import { describe, expect, it } from 'vitest';
import { proposedEntities } from './proposedEntities';

describe('agent/skill mới trong đề xuất Template (Spec 082)', () => {
  it('lấy agent tạo mới và skill thêm mới kèm tên và YAML đề xuất', () => {
    const entities = proposedEntities('prop-1', {
      status: 'ok',
      items: [
        { section: 'agents', id: 'new-agent-1', change: 'create',
          diff: '--- a\n+++ b\n+agent_id: new-agent-1\n+display_name: "Trợ lý kho"\n+tools: [kho_read]' },
        { section: 'skills', id: 'stock-review', change: 'add', diff: "+++ b\n+name: 'Rà tồn kho'\n+description: x" },
        { section: 'agents', id: 'old-agent', change: 'update', diff: '+display_name: Cũ' },
        { section: 'roles', id: 'kho', change: 'add', diff: '+x' },
      ],
    } as Parameters<typeof proposedEntities>[1]);
    expect(entities).toEqual([
      { proposalId: 'prop-1', section: 'agents', id: 'new-agent-1', name: 'Trợ lý kho',
        yaml: 'agent_id: new-agent-1\ndisplay_name: "Trợ lý kho"\ntools: [kho_read]' },
      { proposalId: 'prop-1', section: 'skills', id: 'stock-review', name: 'Rà tồn kho',
        yaml: "name: 'Rà tồn kho'\ndescription: x" },
    ]);
  });

  it('đề xuất không đọc được thì không có gì', () => {
    expect(proposedEntities('p', null)).toEqual([]);
    expect(proposedEntities('p', { status: 'unavailable' })).toEqual([]);
  });
});
