import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { Sidebar } from './Sidebar';
import { DEV_PERSONAS } from '../../api/identities';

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
