import { describe, expect, it } from 'vitest';
import { shortTaskTitle } from './StepCards';

describe('shortTaskTitle', () => {
  it('Spec 097: câu đầu của dòng đầu có chữ, không còn markdown, tối đa 60 ký tự cắt ở ranh giới từ', () => {
    expect(shortTaskTitle('**Kiểm tra** `xe` 51A. Sau đó báo lại.\n- lốp')).toBe('Kiểm tra xe 51A');
    expect(shortTaskTitle('```\n## Rà soát [kế hoạch](cai:ticket/3):\n')).toBe('Rà soát kế hoạch');
    const title = shortTaskTitle(`Lập ${'lịch bảo dưỡng '.repeat(10)}`);
    expect(title.length).toBeLessThanOrEqual(60);
    expect(title).toMatch(/(?:lịch|bảo|dưỡng)…$/);
    expect(shortTaskTitle(null)).toBe('');
  });
});
