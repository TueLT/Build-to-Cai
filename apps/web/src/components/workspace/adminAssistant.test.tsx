import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { AdminAssistantContext, AskAssistantButton } from './adminAssistant';

describe('AskAssistantButton', () => {
  it('không có trợ lý (context rỗng) thì không hiện', () => {
    render(<AskAssistantButton />);
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('hiện "Hỏi <tên>"; bấm gọi ask() không kèm nội dung', () => {
    const ask = vi.fn();
    render(<AdminAssistantContext.Provider value={{ agentId: 'a', name: 'Admin assistant', ask }}><AskAssistantButton /></AdminAssistantContext.Provider>);
    fireEvent.click(screen.getByRole('button', { name: 'Hỏi Admin assistant' }));
    expect(ask).toHaveBeenCalledWith(undefined);
  });

  it('nút theo ngữ cảnh gửi đúng nội dung (run / ticket)', () => {
    const ask = vi.fn();
    render(
      <AdminAssistantContext.Provider value={{ agentId: 'a', name: 'Admin assistant', ask }}>
        <AskAssistantButton label="assistant.askRun" prompt="Phân tích run run_1" />
      </AdminAssistantContext.Provider>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Hỏi Admin assistant về run này' }));
    expect(ask).toHaveBeenCalledWith('Phân tích run run_1');
  });
});
