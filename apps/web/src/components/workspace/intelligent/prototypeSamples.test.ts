import { describe, expect, it } from 'vitest';
import { isDemoTodoPrompt } from './prototypeSamples';

describe('bản demo tạo widget: chỉ prompt todo mới dựng thẻ', () => {
  it.each(['Tạo todo list việc cần làm trước giao ca', 'Danh sách việc cần làm hôm nay', 'checklist giao ca', 'Create a to-do list'])(
    'nhận "%s"', (prompt) => expect(isDemoTodoPrompt(prompt)).toBe(true));
  it.each(['Trạm sạc nào đang nghẽn?', 'Tình trạng sẵn sàng của đội xe', 'dashboard nhu cầu khu vực'])(
    'từ chối "%s"', (prompt) => expect(isDemoTodoPrompt(prompt)).toBe(false));
});
