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

  it('Spec 090: lấy agent và skill mới từ diff theo file', () => {
    const entities = proposedEntities('prop-2', {
      status: 'ok',
      files: [
        { path: 'roles.yaml', change: 'update', diff: '+  - kho' },
        { path: 'agents/kho-bot.yaml', change: 'create',
          diff: '--- a\n+++ b\n@@ -0,0 +1,2 @@\n+member_id: kho-bot\n+display_name: Trợ lý kho' },
        { path: 'agents/old.yaml', change: 'disable', diff: '+disabled: true' },
        { path: 'skills/stock-review/SKILL.md', change: 'add', diff: '+---\n+name: Rà tồn kho\n+---' },
        { path: 'skills/stock-review/references/notes.md', change: 'add', diff: '+x' },
      ],
    } as Parameters<typeof proposedEntities>[1]);
    expect(entities.map(({ section, id, name }) => ({ section, id, name }))).toEqual([
      { section: 'agents', id: 'kho-bot', name: 'Trợ lý kho' },
      { section: 'skills', id: 'stock-review', name: 'Rà tồn kho' },
    ]);
  });

  it('đề xuất không đọc được thì không có gì', () => {
    expect(proposedEntities('p', null)).toEqual([]);
    expect(proposedEntities('p', { status: 'unavailable' })).toEqual([]);
  });
});
