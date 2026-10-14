import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { useSkillSlashMenu, type LoadSkills } from './SkillSlashMenu';
import { ChatComposer } from '../common/ChatComposer';

const SKILLS = [
  { skill_id: 'stock-review', name: 'Rà soát tồn kho', description: 'Dùng khi cần rà soát tồn kho theo kho' },
  { skill_id: 'ticket-triage', name: 'Phân loại phiếu', description: 'Dùng khi phân loại phiếu sự cố' },
];

function Harness({ loadSkills, agentId = 'stock-analyst' }: { loadSkills: LoadSkills; agentId?: string }) {
  const [value, setValue] = useState('');
  const slash = useSkillSlashMenu({ value, setValue, agentId, loadSkills });
  return (
    <ChatComposer value={value} onChange={setValue} onSubmit={(event) => event.preventDefault()} ariaLabel="Tin nhắn"
      onKeyDown={slash.onKeyDown} inputProps={slash.inputProps} popover={slash.menu} trailing={null} />
  );
}

describe('menu "/" skill', () => {
  it('tải skill_options thật của agent khi gõ "/", lọc theo tên/mô tả, Enter chèn /<skill_id>', async () => {
    const loadSkills = vi.fn<LoadSkills>().mockResolvedValue(SKILLS);
    render(<Harness loadSkills={loadSkills} />);
    const input = screen.getByRole('combobox', { name: 'Tin nhắn' });
    expect(loadSkills).not.toHaveBeenCalled();

    fireEvent.change(input, { target: { value: '/' } });
    expect(await screen.findByRole('option', { name: /Rà soát tồn kho/ })).toBeInTheDocument();
    // Mỗi skill một dòng id · tên; mô tả không hiện nhưng vẫn dùng để lọc.
    expect(screen.queryByText('Dùng khi phân loại phiếu sự cố')).toBeNull();
    expect(loadSkills).toHaveBeenCalledTimes(1);
    expect(loadSkills.mock.calls[0][0]).toBe('stock-analyst');

    fireEvent.change(input, { target: { value: '/sự' } });
    expect(screen.getAllByRole('option').map((option) => option.textContent)).toEqual(['/ticket-triagePhân loại phiếu']);
    fireEvent.change(input, { target: { value: '/phiếu' } });
    expect(screen.getAllByRole('option')).toHaveLength(1);
    fireEvent.keyDown(input, { key: 'Enter' });
    await waitFor(() => expect(input).toHaveValue('/ticket-triage '));
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
    // Không gọi lại API khi mở menu lần nữa cho cùng agent.
    fireEvent.change(input, { target: { value: '/' } });
    await screen.findAllByRole('option');
    expect(loadSkills).toHaveBeenCalledTimes(1);
  });

  it('agent không có skill hoặc lỗi tải: báo rõ, Esc đóng menu', async () => {
    const empty = vi.fn<LoadSkills>().mockResolvedValue([]);
    const { unmount } = render(<Harness loadSkills={empty} />);
    fireEvent.change(screen.getByRole('combobox'), { target: { value: '/' } });
    expect(await screen.findByText('Agent này chưa được gán skill nào.')).toBeInTheDocument();
    fireEvent.keyDown(screen.getByRole('combobox'), { key: 'Escape' });
    expect(screen.queryByText('Agent này chưa được gán skill nào.')).not.toBeInTheDocument();
    unmount();

    render(<Harness loadSkills={vi.fn<LoadSkills>().mockRejectedValue(new Error('403'))} />);
    fireEvent.change(screen.getByRole('combobox'), { target: { value: '/' } });
    expect(await screen.findByText('Không tải được skill của agent này.')).toBeInTheDocument();
  });
});
