import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { AnswerActions } from './AnswerActions';

describe('AnswerActions', () => {
  it('chép nguyên văn markdown của câu trả lời', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    render(<AnswerActions text={'## Kết quả\n- 18 SKU'} fileName="cai-m1.md" />);
    fireEvent.click(screen.getByRole('button', { name: 'Sao chép câu trả lời' }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('## Kết quả\n- 18 SKU'));
    expect(await screen.findByRole('button', { name: 'Đã chép câu trả lời' })).toBeInTheDocument();
  });

  it('tải câu trả lời thành file .md', () => {
    const createObjectURL = vi.fn(() => 'blob:answer');
    const revokeObjectURL = vi.fn();
    Object.assign(URL, { createObjectURL, revokeObjectURL });
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    render(<AnswerActions text="Nội dung" fileName="cai-m1.md" />);
    fireEvent.click(screen.getByRole('button', { name: 'Tải câu trả lời (.md)' }));
    expect(createObjectURL).toHaveBeenCalledWith(expect.any(Blob));
    expect(click).toHaveBeenCalled();
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:answer');
    click.mockRestore();
  });
});
