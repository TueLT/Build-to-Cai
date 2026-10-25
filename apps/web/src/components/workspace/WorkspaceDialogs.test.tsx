import { createRef } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { act, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { WorkspaceDialogs, type WorkspaceDialogsHandle } from './WorkspaceDialogs';

/** Spec 140 §3, §7, D16: bảng lệnh, phím tắt, góp ý mở qua handle (khung app không giữ state mở), mỗi lúc một hộp. */
function renderDialogs() {
  const ref = createRef<WorkspaceDialogsHandle>();
  render(<MemoryRouter><WorkspaceDialogs ref={ref} devUser="user-a" palette={{ items: [], suggested: [] }}
    onOpenMessage={vi.fn()} onOpenFile={vi.fn()} /></MemoryRouter>);
  return ref;
}

describe('WorkspaceDialogs', () => {
  it('mở hộp này thì hộp kia đóng; Ctrl/⌘ K bật/tắt bảng lệnh', async () => {
    const dialogs = renderDialogs();
    act(() => dialogs.current!.open('palette'));
    expect(screen.getByRole('dialog', { name: 'Tìm kiếm và lệnh' })).toBeInTheDocument();

    act(() => dialogs.current!.open('shortcuts'));
    expect(await screen.findByRole('dialog', { name: 'Phím tắt' })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Tìm kiếm và lệnh' })).not.toBeInTheDocument());

    act(() => dialogs.current!.toggle('palette'));
    expect(screen.getByRole('dialog', { name: 'Tìm kiếm và lệnh' })).toBeInTheDocument();
    act(() => dialogs.current!.toggle('palette'));
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Tìm kiếm và lệnh' })).not.toBeInTheDocument());
  });
});
