import { describe, expect, it } from 'vitest';
import { previewText, replaceRefs, stripCitations } from './displayText';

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

describe('previewText (Spec 097)', () => {
  it('bỏ markdown, gộp xuống dòng thành một dòng (acceptance 1)', () => {
    expect(previewText('**Xe 51A** cần `bảo dưỡng`:\n- lốp\n- phanh [xem](cai:ticket/3)'))
      .toBe('Xe 51A cần bảo dưỡng: lốp phanh xem');
  });

  it('bỏ từng loại markdown ở §1', () => {
    expect(previewText('```ts\nconst a = 1;\n```\nxong')).toBe('const a = 1; xong');
    expect(previewText('## Tiêu đề\n> trích dẫn\n* sao\n+ cộng\n1. một\n2) hai')).toBe('Tiêu đề trích dẫn sao cộng một hai');
    expect(previewText('- [ ] việc chưa xong\n- [x] việc đã xong')).toBe('việc chưa xong việc đã xong');
    expect(previewText('__đậm__ *nghiêng* _nghiêng_ ~~gạch~~ ***cả hai***')).toBe('đậm nghiêng nghiêng gạch cả hai');
    expect(previewText('Ảnh ![sơ đồ](https://x/y.png) và <https://cai.example/a>')).toBe('Ảnh sơ đồ và https://cai.example/a');
    expect(previewText('Dòng<br>mới <b>đậm</b> <span class="x">chữ</span>')).toBe('Dòng mới đậm chữ');
    expect(previewText('| Xe | Km |\n|---|:---:|\n| 51A | 120 |')).toBe('Xe Km 51A 120');
    expect(previewText('Phạm vi kho A [51c3c6cba2364ac6b28efde5864f464c:0].\n\n---\nHết')).toBe('Phạm vi kho A. Hết');
  });

  it('giữ chữ không phải markdown', () => {
    expect(previewText('sheets_read_rendered và gsm-quan-ly-doi-xe')).toBe('sheets_read_rendered và gsm-quan-ly-doi-xe');
    expect(previewText('Nhiệt độ -5 độ, 2 * 3 = 6, khung [06:00–08:00]')).toBe('Nhiệt độ -5 độ, 2 * 3 = 6, khung [06:00–08:00]');
    expect(previewText('')).toBe('');
    expect(previewText(null)).toBe('');
  });

  it('chữ dài: tối đa max + 1 ký tự, kết thúc bằng "…", không cắt giữa từ (acceptance 2)', () => {
    const words = Array.from({ length: 100 }, (_, index) => `từ${index}`);
    const long = words.join(' ').slice(0, 400);
    expect(long).toHaveLength(400);
    const preview = previewText(long);
    expect(preview.length).toBeLessThanOrEqual(151);
    expect(preview.endsWith('…')).toBe(true);
    expect(words).toContain(preview.slice(0, -1).split(' ').at(-1));
    expect(previewText(long, Infinity)).toBe(long.trim());
    expect(previewText('một hai ba', 7)).toBe('một hai…');
    expect(previewText('x'.repeat(200), 10)).toBe(`${'x'.repeat(10)}…`);
  });
});
