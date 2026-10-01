import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { Sidebar } from './Sidebar';
import { DEV_PERSONAS } from '../../api/identities';
import { jsonResponse, stubFetch } from '../../test/apiStub';

const USER = 'user-sample-manager';
const AGENT = { agent_id: 'sample-orchestrator', name: 'Điều phối rà soát kho', description: '' };

function conversation(id: string, createdAt: string, title: string | null) {
  return { conversation_id: id, target_agent_id: AGENT.agent_id, created_at: createdAt, version: 1, title };
}

describe('hội thoại trong sidebar (Spec 020)', () => {
  it('hiện tiêu đề từ tin nhắn đầu, chưa có thì "Hội thoại n"; không hiện id hay ngày giờ', () => {
    const onSelectConversation = vi.fn();
    const titled = conversation('conv-2', '2026-09-28T02:00:00Z', 'Tồn kho kho-a tuần này?');
    render(
      <MemoryRouter>
        <Sidebar
          currentPage="workspace" onSelectPage={vi.fn()} currentPersona={DEV_PERSONAS[USER]} onSelectPersona={vi.fn()}
          onLogout={vi.fn()} personas={DEV_PERSONAS} pendingTaskCount={0} agents={[AGENT]}
          conversations={[titled, conversation('conv-1', '2026-09-28T01:00:00Z', null)]}
          conversationsLoading={false} conversationsError={null} onReloadConversations={vi.fn()}
          onNewConversation={vi.fn()} onSelectConversation={onSelectConversation}
          isMobileOpen={false} onCloseMobile={vi.fn()}
        />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: /Điều phối rà soát kho/ }));
    const titles = screen.getAllByRole('button').map((button) => button.textContent?.trim())
      .filter((text) => text === 'Tồn kho kho-a tuần này?' || text === 'Hội thoại 1');
    expect(titles).toEqual(['Tồn kho kho-a tuần này?', 'Hội thoại 1']);
    expect(screen.queryByText(/conv-/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Tồn kho kho-a tuần này?' }));
    expect(onSelectConversation).toHaveBeenCalledWith(titled);
  });
});

describe('trao đổi giữa agent trong sidebar (Spec 037)', () => {
  it('hội thoại có trao đổi mở được danh sách lồng nhau với trạng thái; bấm thì mở trao đổi', async () => {
    const thread = (id: string, from: string, to: string, depth: number, parent: string | null, status: string) => ({
      thread_id: id, conversation_id: 'conv-1', parent_thread_id: parent, depth, root_run_id: 'run-1', request_id: 'req-1',
      parent_run_id: 'run-1', child_run_id: `run-${id}`, from_agent_ref: from, to_agent_ref: to, objective_preview: 'Viec',
      status, wait_reason: null, message_count: 1, created_at: '2026-09-28T01:00:00Z', updated_at: '2026-09-28T01:05:00Z',
      with_state: status === 'done' ? 'synthesizing' : 'working', with_ref: status === 'done' ? from : to,
      result_preview: null,
    });
    const stub = stubFetch((url) => url.includes('/conversations/conv-1/threads')
      ? jsonResponse({ items: [thread('asg-1', AGENT.agent_id, 'stock-analyst', 0, null, 'working'),
        thread('asg-2', 'stock-analyst', 'policy-reader', 1, 'asg-1', 'done')], next_cursor: null })
      : undefined);
    const onOpenThread = vi.fn();
    render(
      <MemoryRouter>
        <Sidebar
          currentPage="conversation" onSelectPage={vi.fn()} currentPersona={DEV_PERSONAS[USER]} onSelectPersona={vi.fn()}
          onLogout={vi.fn()} personas={DEV_PERSONAS} pendingTaskCount={0} agents={[AGENT]}
          conversations={[{ ...conversation('conv-1', '2026-09-28T01:00:00Z', 'Ton kho'), thread_count: 2 },
            conversation('conv-2', '2026-09-28T00:00:00Z', 'Khong giao viec')]}
          conversationsLoading={false} conversationsError={null} onReloadConversations={vi.fn()}
          onNewConversation={vi.fn()} onSelectConversation={vi.fn()} onOpenThread={onOpenThread}
          isMobileOpen={false} onCloseMobile={vi.fn()}
        />
      </MemoryRouter>
    );
    fireEvent.click(screen.getByRole('button', { name: /Điều phối rà soát kho/ }));
    // Chỉ hội thoại có trao đổi mới có nút mở; chưa mở thì chưa tải.
    const toggles = screen.getAllByRole('button', { name: 'Trao đổi giữa agent của hội thoại này (2)' });
    expect(toggles).toHaveLength(1);
    expect(stub.callsTo('/threads')).toHaveLength(0);
    fireEvent.click(toggles[0]);

    const list = await screen.findByRole('list', { name: 'Trao đổi giữa agent' });
    const items = within(list).getAllByRole('button');
    expect(items.map((item) => item.textContent)).toEqual([
      'sample-orchestrator → stock-analyststock-analyst đang làmđang làm',
      'stock-analyst → policy-readerchờ stock-analyst tổng hợpxong']);
    expect(within(list).getAllByRole('img', { name: 'Có cập nhật mới' })).toHaveLength(2);
    expect(items[1].closest('li')).toHaveStyle({ paddingLeft: '10px' });
    fireEvent.click(items[1]);
    expect(onOpenThread).toHaveBeenCalledWith('conv-1', 'asg-2');
  });
});
