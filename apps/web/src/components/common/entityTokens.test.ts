import { describe, expect, it } from 'vitest';
import { entityOf, splitEntities, type EntityToken } from './entityTokens';

const TOKENS: EntityToken[] = [
  { token: 'new-agent-1', ref: 'agent:new-agent-1' },
  { token: 'sub-agent-1', ref: 'agent:sub-agent-1' },
  { token: 'A02 Tình trạng xe', ref: 'agent:gsm-a02' },
  { token: 'A02', ref: 'agent:gsm-a02' },
  { token: 'stock-review', ref: 'skill:stock-review' },
  { token: 'remembering', ref: 'skill:remembering' },
  { token: 'stock-review', ref: 'proposed:skills:stock-review' },
];

const refs = (text: string, tickets = false) => splitEntities(text, TOKENS, { tickets })
  .flatMap((part) => (typeof part === 'string' ? [] : [`${part.ref}=${part.text}`]));

describe('nhận diện thực thể trong chữ (Spec 082)', () => {
  it('tên agent và id skill thành đoạn nhắc, chữ còn lại giữ nguyên', () => {
    const parts = splitEntities('new-agent-1 sẽ được giao việc cho sub-agent-1, dùng skill stock-review.', TOKENS);
    expect(parts).toEqual([
      { ref: 'agent:new-agent-1', text: 'new-agent-1' }, ' sẽ được giao việc cho ',
      { ref: 'agent:sub-agent-1', text: 'sub-agent-1' }, ', dùng skill ',
      { ref: 'skill:stock-review', text: 'stock-review' }, '.',
    ]);
  });

  it('khớp nguyên từ: không ăn vào id dài hơn, không khớp sau @ hay #, phân biệt hoa thường', () => {
    expect(refs('new-agent-10 và xnew-agent-1 và new-agent-1x')).toEqual([]);
    expect(refs('@A02 nhắc, gsm-a02-x, a02')).toEqual([]);
    expect(refs('(A02)')).toEqual(['agent:gsm-a02=A02']);
  });

  it('token dài khớp trước; token trùng thì token đứng trước thắng', () => {
    expect(refs('Hỏi A02 Tình trạng xe nhé')).toEqual(['agent:gsm-a02=A02 Tình trạng xe']);
    expect(refs('stock-review')).toEqual(['skill:stock-review=stock-review']);
  });

  it('token một từ chữ thường chỉ khớp khi đứng riêng trong code', () => {
    expect(refs('agent đang remembering')).toEqual([]);
    expect(entityOf(' remembering ', TOKENS)).toBe('skill:remembering');
    expect(entityOf('remembering thêm', TOKENS)).toBeUndefined();
  });

  it('T-n thành ticket chỉ khi viewer dùng được Tickets', () => {
    expect(refs('Xem T-12 và T-3x', true)).toEqual(['ticket:12=T-12']);
    expect(refs('Xem T-12', false)).toEqual([]);
    expect(entityOf('T-7', TOKENS, { tickets: true })).toBe('ticket:7');
  });
});
