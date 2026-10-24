import { describe, expect, it, vi } from 'vitest';
import { loadRunTree } from './client';
import { errorResponse, jsonResponse } from '../test/apiStub';

const OPTIONS = { devUser: 'user-sample-manager' };
const run = (id: string, children: string[] = []) => ({ run_id: id, status: 'running', wait_reason: null, wait_id: null,
  wait_revision: null, proposal_id: null, agent_ref: 'a', child_refs: children, output_refs: [], version: 1 });

describe('loadRunTree (Spec 140 D16)', () => {
  it('run con gợi ý đọc cùng lượt với run gốc; gợi ý ngoài cây bị bỏ; gợi ý đọc lỗi thì đọc lại như child thường', async () => {
    const calls: string[] = [];
    let openRoot = () => {};
    const rootGate = new Promise<void>((resolve) => { openRoot = resolve; });
    let childFails = true;
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      const id = url.split('/runs/')[1];
      calls.push(id);
      if (id === 'root') { await rootGate; return jsonResponse(run('root', ['child-a', 'child-b'])); }
      if (id === 'child-b' && childFails) { childFails = false; return errorResponse(503, 'unavailable', 'tạm lỗi'); }
      return jsonResponse(run(id));
    }));
    const tree = loadRunTree(['root'], OPTIONS, undefined, ['child-a', 'child-b', 'other-request-child']);
    await vi.waitFor(() => expect(calls).toEqual(['root', 'child-a', 'child-b', 'other-request-child']));
    openRoot();
    const views = await tree;
    expect(views.map((view) => view.run_id).sort()).toEqual(['child-a', 'child-b', 'root']);
    // child-b đọc lỗi lúc là gợi ý: đọc lại một lần khi cha cho biết nó là con.
    expect(calls.filter((id) => id === 'child-b')).toHaveLength(2);
  });

  it('không gợi ý: như trước, child đọc sau cha; child đọc lỗi thì cả cây lỗi', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const id = String(input).split('/runs/')[1];
      if (id === 'root') return jsonResponse(run('root', ['child']));
      return errorResponse(403, 'forbidden', 'không đủ quyền');
    }));
    await expect(loadRunTree(['root'], OPTIONS)).rejects.toMatchObject({ status: 403 });
  });
});
