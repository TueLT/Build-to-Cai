import { describe, expect, it } from 'vitest';
import { replaceRefs, stripCitations } from './displayText';

/** Dữ liệu tổng hợp; id có dạng như id thật của evidence/corpus, không phải dữ liệu thật. */
describe('stripCitations', () => {
  it('bỏ mã trích dẫn thô model chèn vào văn bản kế hoạch', () => {
    expect(stripCitations('Phạm vi kho A [51c3c6cba2364ac6b28efde5864f464c:0].')).toBe('Phạm vi kho A.');
    expect(stripCitations('Theo quy trình [mau-ke-hoach/1o4mAbCdEf#**4\\. Nguyên tắc chung**] và số liệu'))
      .toBe('Theo quy trình và số liệu');
    expect(stripCitations('Hai nguồn [51c3c6cba2364ac6b28efde5864f464c:1, mcp:fleet_export_kpi:0123456789abcdef0123456789abcdef]'))
      .toBe('Hai nguồn');
    expect(stripCitations('Tính lại [sandbox:call_1]; đối chiếu [file:rf_123]')).toBe('Tính lại; đối chiếu');
  });

  it('giữ nguyên ngoặc vuông không phải mã nguồn', () => {
    expect(stripCitations('Khung [06:00–08:00] và mục [a]')).toBe('Khung [06:00–08:00] và mục [a]');
    expect(stripCitations('')).toBe('');
    expect(stripCitations(null)).toBeNull();
  });
});

describe('replaceRefs', () => {
  const names = new Map([['agent-dieu-phoi', 'Điều phối mẫu'], ['agent', 'Không dùng'], ['user-a', 'Người A']]);

  it('thay id đứng riêng bằng tên hiển thị, không thay một phần của id dài hơn', () => {
    expect(replaceRefs('Kế hoạch của agent-dieu-phoi: Rà soát', names)).toBe('Kế hoạch của Điều phối mẫu: Rà soát');
    expect(replaceRefs('Duyệt bước của agent-dieu-phoi-2', names)).toBe('Duyệt bước của agent-dieu-phoi-2');
    expect(replaceRefs('Giao việc cho user-a.', names)).toBe('Giao việc cho Người A.');
  });

  it('id lạ hoặc danh bạ rỗng: giữ nguyên', () => {
    expect(replaceRefs('Kế hoạch của agent-khac', names)).toBe('Kế hoạch của agent-khac');
    expect(replaceRefs('Kế hoạch của agent-dieu-phoi', new Map())).toBe('Kế hoạch của agent-dieu-phoi');
  });
});
