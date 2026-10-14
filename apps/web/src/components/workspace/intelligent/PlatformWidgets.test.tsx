import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ActionWidget } from './PlatformWidgets';
import { MANAGER, REVIEWER, task } from '../../../test/fixtures';

describe('ActionWidget "Cần bạn xử lý"', () => {
  it('việc giao cho mình còn chờ nhận hiện "Chờ bạn nhận"; không có gì thì báo trống', () => {
    const open = task({ task_id: 'task-1', objective: 'Kiểm tra kho A', status: 'open', assignee_ref: MANAGER });
    const { rerender } = render(
      <ActionWidget size="m" unread={[]} waiting={[open]} humanize={(text) => text} refLabel={(ref) => ref}
        onOpenNotification={vi.fn()} onSelectTask={vi.fn()} />
    );
    expect(screen.getByText('Kiểm tra kho A')).toBeInTheDocument();
    expect(screen.getByText(/Chờ bạn nhận/)).toBeInTheDocument();

    const waiting = task({ task_id: 'task-2', objective: 'Đối soát', status: 'waiting', assignee_ref: REVIEWER });
    rerender(
      <ActionWidget size="m" unread={[]} waiting={[waiting]} humanize={(text) => text} refLabel={() => 'Chuyên viên'}
        onOpenNotification={vi.fn()} onSelectTask={vi.fn()} />
    );
    expect(screen.getByText(/Chuyên viên/)).toBeInTheDocument();
    expect(screen.queryByText(/Chờ bạn nhận/)).not.toBeInTheDocument();

    rerender(
      <ActionWidget size="m" unread={[]} waiting={[]} humanize={(text) => text} refLabel={(ref) => ref}
        onOpenNotification={vi.fn()} onSelectTask={vi.fn()} />
    );
    expect(screen.getByText('Không có việc nào đang chờ bạn.')).toBeInTheDocument();
  });
});
