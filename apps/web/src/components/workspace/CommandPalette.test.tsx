import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LayoutGrid, MessageSquare, UserRound } from 'lucide';
import { CommandPalette, type PaletteItem } from './CommandPalette';

const searchWorkspace = vi.fn();
vi.mock('../../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/client')>()),
  searchWorkspace: (...args: unknown[]) => searchWorkspace(...args),
}));

/** Spec 140 D4, §3 (north-star NV-1, NV-3, CV-16): bảng lệnh khớp không dấu, chọn bằng bàn phím, lọc theo loại. */
function item(id: string, kind: PaletteItem['kind'], label: string, run = vi.fn(), keywords?: string): PaletteItem {
  return { id, kind, label, run, keywords, icon: kind === 'page' ? LayoutGrid : kind === 'member' ? UserRound : MessageSquare };
}

const hit = {
  message_id: 'msg-1', author_ref: 'user-a', created_at: '2026-10-21T10:00:00Z', snippet: '…đơn hàng bị trễ ở kho…',
  conversation: { conversation_id: 'conv-1', kind: 'direct' as const, room_id: null, title: 'Đơn tuần', target_agent_id: 'a1' },
};

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  searchWorkspace.mockReset();
  searchWorkspace.mockResolvedValue({ messages: [hit], files: [] });
});
afterEach(() => vi.useRealTimers());

function renderPalette(overrides: Partial<React.ComponentProps<typeof CommandPalette>> = {}) {
  const props = {
    open: true, onClose: vi.fn(), devUser: 'user-a', onOpenMessage: vi.fn(), onOpenFile: vi.fn(),
    items: [
      item('page:overview', 'page', 'Tổng quan'), item('page:tasks', 'page', 'Công việc'),
      item('member:b', 'member', 'Trần Thị Bình'), item('conv:1', 'conversation', 'Báo cáo tồn kho'),
    ],
    suggested: [item('page:tasks', 'page', 'Công việc')],
    ...overrides,
  };
  render(<CommandPalette {...props} />);
  return props;
}

describe('CommandPalette', () => {
  it('chưa gõ thì hiện gợi ý; gõ không dấu vẫn khớp, mũi tên chọn, Enter chạy và đóng', () => {
    const props = renderPalette();
    const input = screen.getByRole('combobox', { name: /Tìm trang/ });
    expect(input).toHaveFocus();
    expect(screen.getAllByRole('option').map((option) => option.textContent)).toEqual(['Công việc']);

    fireEvent.change(input, { target: { value: 'tong quan' } });
    expect(screen.getByRole('option', { name: /Tổng quan/ })).toHaveAttribute('aria-selected', 'true');
    fireEvent.change(input, { target: { value: 'binh' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(props.items[2].run).toHaveBeenCalled();
    expect(props.onClose).toHaveBeenCalled();
  });

  it('lọc theo loại và tìm tin nhắn ở server (chờ gõ xong), mở tin bằng Enter', async () => {
    const props = renderPalette();
    const input = screen.getByRole('combobox');
    fireEvent.click(screen.getByRole('button', { name: 'Tin nhắn' }));
    expect(screen.getByRole('button', { name: 'Tin nhắn' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.change(input, { target: { value: 'kho' } });
    expect(searchWorkspace).not.toHaveBeenCalled();
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    expect(searchWorkspace).toHaveBeenCalledWith('kho', expect.objectContaining({ devUser: 'user-a' }));
    const group = screen.getByRole('group', { name: 'Tin nhắn' });
    expect(within(group).getByRole('option')).toHaveTextContent('Đơn tuần');
    // Bộ lọc "Tin nhắn": không còn hội thoại "Báo cáo tồn kho" khớp trên máy.
    expect(screen.queryByRole('option', { name: /Báo cáo tồn kho/ })).not.toBeInTheDocument();
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(props.onOpenMessage).toHaveBeenCalledWith(hit);
  });

  it('không có kết quả thì nói rõ; tệp tìm được mở hội thoại chứa tệp', async () => {
    searchWorkspace.mockResolvedValue({ messages: [], files: [{
      file_id: 'f1', name: 'bang-gia.xlsx', mime_type: 'application/vnd.ms-excel', created_at: '2026-10-21T10:00:00Z',
      conversation: hit.conversation }] });
    const props = renderPalette({ items: [item('file:x', 'page', 'Trang', vi.fn())] });
    const input = screen.getByRole('combobox');
    searchWorkspace.mockResolvedValueOnce({ messages: [], files: [] });
    fireEvent.change(input, { target: { value: 'zzz' } });
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    expect(screen.getByRole('status')).toHaveTextContent('Không có kết quả');
    fireEvent.change(input, { target: { value: 'bang gia' } });
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    const file = screen.getByRole('option', { name: /bang-gia.xlsx/ });
    fireEvent.click(file);
    expect(props.onOpenFile).toHaveBeenCalled();
  });

  it('Esc đóng', () => {
    const props = renderPalette();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(props.onClose).toHaveBeenCalled();
  });
});
