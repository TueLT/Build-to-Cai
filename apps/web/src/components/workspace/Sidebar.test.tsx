import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Sidebar } from './Sidebar';
import { formatPausedSince } from './pausedSince';
import { PinnedAgentsContext, usePinnedAgentsState } from '../../api/usePinnedAgents';
import { HiddenAgentsContext, useHiddenAgentsState } from '../../api/useHiddenAgents';
import { DEV_PERSONAS } from '../../api/identities';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { ApiError, type ConversationView, type OrgMembership } from '../../api/client';
import { renderWithToaster } from '../../test/renderWithToaster';
import { toggleSidebarCollapsed } from '../../lib/sidebarCollapse';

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
          currentPage="workspace" onSelectPage={vi.fn()} currentPersona={DEV_PERSONAS[USER]}
          onLogout={vi.fn()} pendingTaskCount={0} agents={[AGENT]}
          conversations={[titled, conversation('conv-1', '2026-09-28T01:00:00Z', null)]}
          conversationsLoading={false} conversationsError={null} onReloadConversations={vi.fn()}
          onNewConversation={vi.fn()} onSelectConversation={onSelectConversation}
          isMobileOpen={false} onCloseMobile={vi.fn()} onToggleSidebar={vi.fn()}
        />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: /Điều phối rà soát kho/, expanded: false }));
    const titles = screen.getAllByRole('button').map((button) => button.textContent?.trim())
      .filter((text) => text === 'Tồn kho kho-a tuần này?' || text === 'Cuộc trò chuyện 1');
    expect(titles).toEqual(['Tồn kho kho-a tuần này?', 'Cuộc trò chuyện 1']);
    expect(screen.queryByText(/conv-/)).not.toBeInTheDocument();
    // "Hội thoại mới" ở đầu danh sách của agent (trên mọi hội thoại), không ở cuối.
    const labels = screen.getAllByRole('button').map((button) => button.textContent?.trim())
      .filter((text) => text === 'Cuộc trò chuyện mới' || text === 'Tồn kho kho-a tuần này?' || text === 'Cuộc trò chuyện 1');
    expect(labels).toEqual(['Cuộc trò chuyện mới', 'Tồn kho kho-a tuần này?', 'Cuộc trò chuyện 1']);

    fireEvent.click(screen.getByRole('button', { name: 'Tồn kho kho-a tuần này?' }));
    expect(onSelectConversation).toHaveBeenCalledWith(titled);
  });
});

describe('thành viên chưa được cấp quyền agent nào (polish bước 8)', () => {
  it('mục "Agent & cuộc trò chuyện" nói rõ chưa được cấp quyền thay vì để trống dưới tiêu đề', () => {
    render(
      <MemoryRouter>
        <Sidebar
          currentPage="workspace" onSelectPage={vi.fn()} currentPersona={DEV_PERSONAS[USER]}
          onLogout={vi.fn()} pendingTaskCount={0} agents={[{ ...AGENT, can_execute: false }]} noAgentAccess
          conversations={[]} conversationsLoading={false} conversationsError={null} onReloadConversations={vi.fn()}
          onNewConversation={vi.fn()} onSelectConversation={vi.fn()}
          isMobileOpen={false} onCloseMobile={vi.fn()} onToggleSidebar={vi.fn()}
        />
      </MemoryRouter>
    );
    const section = screen.getByRole('region', { name: 'Agent & cuộc trò chuyện' });
    expect(within(section).getByRole('status')).toHaveTextContent('Chưa được cấp quyền dùng agent nào');
  });
});

describe('trạng thái ở thanh bên (Spec 140 §6, AC-3)', () => {
  function renderWith(conversations: ConversationView[], inboxCount = 0) {
    render(
      <MemoryRouter>
        <Sidebar
          currentPage="workspace" onSelectPage={vi.fn()} currentPersona={DEV_PERSONAS[USER]}
          onLogout={vi.fn()} pendingTaskCount={0} inboxCount={inboxCount} agents={[AGENT]} conversations={conversations}
          conversationsLoading={false} conversationsError={null} onReloadConversations={vi.fn()}
          onNewConversation={vi.fn()} onSelectConversation={vi.fn()}
          isMobileOpen={false} onCloseMobile={vi.fn()} onToggleSidebar={vi.fn()}
        />
      </MemoryRouter>
    );
  }

  it('hội thoại chờ bạn: dòng "Đang chờ bạn trả lời", agent có chấm "cần bạn" và nhãn đọc được; mục Cần bạn xử lý có số', () => {
    renderWith([
      { ...conversation('conv-2', '2026-09-28T02:00:00Z', 'Kho nào?'), waiting_reason: 'input' },
      { ...conversation('conv-1', '2026-09-28T01:00:00Z', 'Đang làm'), working: true },
    ], 3);
    const agent = screen.getByRole('button', { name: /Điều phối rà soát kho, 1 cuộc trò chuyện đang chờ bạn/ });
    expect(agent.querySelector('[data-attention="needs"]')).not.toBeNull();
    expect(screen.getByRole('button', { name: /^Cần bạn xử lý/ })).toHaveTextContent('3');
    fireEvent.click(agent);
    expect(screen.getByTestId('conversation-needs-you')).toHaveTextContent('Đang chờ bạn trả lời');
    expect(screen.getByTestId('conversation-working')).toHaveTextContent('Đang chạy');
  });

  it('chỉ có hội thoại đang chạy: chấm "đang chạy"; tạm dừng thì không tính là đang chạy', () => {
    renderWith([{ ...conversation('conv-1', '2026-09-28T01:00:00Z', 'Đang làm'), working: true }]);
    const agent = screen.getByRole('button', { name: /Điều phối rà soát kho, Đang chạy/ });
    expect(agent.querySelector('[data-attention="working"]')).not.toBeNull();
  });

  it('hội thoại tạm dừng: không có chấm, dòng tạm dừng giữ nguyên', () => {
    renderWith([{ ...conversation('conv-1', '2026-09-28T01:00:00Z', 'Dừng'), working: true,
      paused_at: '2026-09-28T01:05:00Z' }]);
    const agent = screen.getByRole('button', { name: /^Điều phối rà soát kho/ });
    expect(agent.querySelector('[data-attention]')).toBeNull();
    fireEvent.click(agent);
    expect(screen.getByTestId('conversation-paused')).toBeInTheDocument();
    expect(screen.queryByTestId('conversation-working')).toBeNull();
  });
});

describe('chưa đọc và ẩn agent ở thanh bên (Spec 140 §6, AC-3, AG-4)', () => {
  const AGENTS = [AGENT, { agent_id: 'policy-reader', name: 'Đọc quy định kho', description: '' }];

  function Providers({ children }: { children: React.ReactNode }) {
    return (
      <PinnedAgentsContext.Provider value={usePinnedAgentsState(USER)}>
        <HiddenAgentsContext.Provider value={useHiddenAgentsState(USER)}>{children}</HiddenAgentsContext.Provider>
      </PinnedAgentsContext.Provider>
    );
  }

  function renderSidebar(conversations: ConversationView[]) {
    render(
      <MemoryRouter>
        <Providers>
          <Sidebar
            currentPage="workspace" onSelectPage={vi.fn()} currentPersona={DEV_PERSONAS[USER]}
            onLogout={vi.fn()} pendingTaskCount={0} agents={AGENTS} conversations={conversations}
            conversationsLoading={false} conversationsError={null} onReloadConversations={vi.fn()}
            onNewConversation={vi.fn()} onSelectConversation={vi.fn()}
            isMobileOpen={false} onCloseMobile={vi.fn()} onToggleSidebar={vi.fn()}
          />
        </Providers>
      </MemoryRouter>
    );
  }

  it('hội thoại có tin mới chưa xem: tên agent đậm và đọc được "có tin chưa đọc", dòng hội thoại có chấm', () => {
    stubFetch(() => undefined);
    renderSidebar([{ ...conversation('conv-1', '2026-09-28T01:00:00Z', 'Kết quả tuần'), unread: true },
      conversation('conv-0', '2026-09-27T01:00:00Z', 'Cũ')]);
    const agent = screen.getByRole('button', { name: /^Điều phối rà soát kho\s*, có tin chưa đọc/ });
    fireEvent.click(agent);
    expect(screen.getAllByTestId('conversation-unread')).toHaveLength(1);
    expect(screen.getByRole('button', { name: /^Kết quả tuần\s*, có tin chưa đọc/ })).toBeInTheDocument();
  });

  it('ẩn agent: rời danh sách, vào nhóm "Agent đã ẩn" (có chấm nếu đang chờ bạn), lưu lên server; hiện lại thì về chỗ cũ', async () => {
    let hidden: string[] = [];
    const stub = stubFetch((url, init) => {
      if (url.includes('/agent-pins')) return jsonResponse({ agent_ids: [], max_pins: 5 });
      if (!url.includes('/hidden-agents')) return undefined;
      if (init?.method === 'PUT') hidden = (JSON.parse(String(init.body)) as { agent_ids: string[] }).agent_ids;
      return jsonResponse({ agent_ids: hidden, max_hidden: 100 });
    });
    renderSidebar([{ ...conversation('conv-1', '2026-09-28T01:00:00Z', 'Kho nào?'), target_agent_id: 'policy-reader',
      waiting_reason: 'input' }]);
    await waitFor(() => expect(stub.callsTo('/hidden-agents')).toHaveLength(1));

    fireEvent.click(screen.getByRole('button', { name: 'Ẩn Đọc quy định kho khỏi thanh bên' }));
    await waitFor(() => expect(hidden).toEqual(['policy-reader']));
    expect(screen.queryByRole('button', { name: /^Đọc quy định kho/, expanded: false })).toBeNull();
    const group = screen.getByRole('button', { name: 'Agent đã ẩn (1)' });
    expect(group.querySelector('.rounded-full')).not.toBeNull();
    fireEvent.click(group);
    const list = screen.getByRole('list', { name: 'Agent đã ẩn (1)' });
    expect(list).toHaveTextContent('Đọc quy định kho');

    fireEvent.click(within(list).getByRole('button', { name: 'Hiện lại Đọc quy định kho ở thanh bên' }));
    await waitFor(() => expect(hidden).toEqual([]));
    expect(screen.getByRole('button', { name: /^Đọc quy định kho/, expanded: false })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Agent đã ẩn/ })).toBeNull();
  });
});

describe('vào thẳng một hội thoại (deep link)', () => {
  it('nhóm của agent tự mở, hội thoại đang xem được đánh dấu; số hội thoại có nhãn cho trình đọc màn hình', () => {
    const titled = conversation('conv-2', '2026-09-28T02:00:00Z', 'Tồn kho kho-a tuần này?');
    render(
      <MemoryRouter>
        <Sidebar
          currentPage="workspace" onSelectPage={vi.fn()} currentPersona={DEV_PERSONAS[USER]}
          onLogout={vi.fn()} pendingTaskCount={0} agents={[AGENT]}
          conversations={[titled, conversation('conv-1', '2026-09-28T01:00:00Z', null)]}
          conversationsLoading={false} conversationsError={null} onReloadConversations={vi.fn()}
          onNewConversation={vi.fn()} onSelectConversation={vi.fn()} activeConversationId="conv-2"
          isMobileOpen={false} onCloseMobile={vi.fn()} onToggleSidebar={vi.fn()}
        />
      </MemoryRouter>
    );
    expect(screen.getByRole('button', { name: /Điều phối rà soát kho/, expanded: true })).toHaveTextContent('2 cuộc trò chuyện');
    expect(screen.getByRole('button', { name: 'Tồn kho kho-a tuần này?' })).toHaveAttribute('aria-current', 'page');
  });

  it('hội thoại về trước danh bạ agent: chờ danh bạ rồi mới mở nhóm, không mở nhầm "Hội thoại khác" (Spec 140 D16)', () => {
    const titled = conversation('conv-2', '2026-09-28T02:00:00Z', 'Tồn kho kho-a tuần này?');
    const sidebar = (agentsLoading: boolean) => (
      <MemoryRouter>
        <Sidebar
          currentPage="workspace" onSelectPage={vi.fn()} currentPersona={DEV_PERSONAS[USER]}
          onLogout={vi.fn()} pendingTaskCount={0} agents={agentsLoading ? [] : [AGENT]} agentsLoading={agentsLoading}
          conversations={[titled]} conversationsLoading={false} conversationsError={null} onReloadConversations={vi.fn()}
          onNewConversation={vi.fn()} onSelectConversation={vi.fn()} activeConversationId="conv-2"
          isMobileOpen={false} onCloseMobile={vi.fn()} onToggleSidebar={vi.fn()}
        />
      </MemoryRouter>
    );
    const { rerender } = render(sidebar(true));
    rerender(sidebar(false));
    expect(screen.getByRole('button', { name: /Điều phối rà soát kho/, expanded: true })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Tồn kho kho-a tuần này?' })).toHaveAttribute('aria-current', 'page');
  });
});

describe('xóa hội thoại riêng trong sidebar', () => {
  const titled = conversation('conv-2', '2026-09-28T02:00:00Z', 'Tồn kho kho-a tuần này?');

  function renderSidebar(onDeleteConversation?: (c: ReturnType<typeof conversation>) => Promise<void>) {
    renderWithToaster(
      <MemoryRouter>
        <Sidebar
          currentPage="workspace" onSelectPage={vi.fn()} currentPersona={DEV_PERSONAS[USER]}
          onLogout={vi.fn()} pendingTaskCount={0} agents={[AGENT]} conversations={[titled]}
          conversationsLoading={false} conversationsError={null} onReloadConversations={vi.fn()}
          onNewConversation={vi.fn()} onSelectConversation={vi.fn()} onDeleteConversation={onDeleteConversation}
          isMobileOpen={false} onCloseMobile={vi.fn()} onToggleSidebar={vi.fn()}
        />
      </MemoryRouter>
    );
    fireEvent.click(screen.getByRole('button', { name: /Điều phối rà soát kho/, expanded: false }));
  }

  it('hỏi xác nhận trước khi xóa; "Hủy" giữ nguyên, "Xóa" gọi onDeleteConversation với đúng hội thoại', async () => {
    const onDeleteConversation = vi.fn().mockResolvedValue(undefined);
    renderSidebar(onDeleteConversation);

    fireEvent.click(screen.getByRole('button', { name: 'Xóa cuộc trò chuyện "Tồn kho kho-a tuần này?"' }));
    const confirm = screen.getByRole('group', { name: 'Xóa cuộc trò chuyện "Tồn kho kho-a tuần này?"' });
    expect(within(confirm).getByText('Xóa cuộc trò chuyện này?')).toBeInTheDocument();
    fireEvent.click(within(confirm).getByRole('button', { name: 'Hủy' }));
    expect(onDeleteConversation).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Tồn kho kho-a tuần này?' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Xóa cuộc trò chuyện "Tồn kho kho-a tuần này?"' }));
    fireEvent.click(screen.getByRole('button', { name: 'Xóa' }));
    await waitFor(() => expect(onDeleteConversation).toHaveBeenCalledWith(titled));
  });

  it('409 conversation_busy: toast nhắc hủy tiến trình trước, hội thoại vẫn còn', async () => {
    const busy = new ApiError(409, { code: 'conversation_busy', message: 'busy' });
    renderSidebar(vi.fn().mockRejectedValue(busy));

    fireEvent.click(screen.getByRole('button', { name: 'Xóa cuộc trò chuyện "Tồn kho kho-a tuần này?"' }));
    fireEvent.click(screen.getByRole('button', { name: 'Xóa' }));

    expect(await screen.findByText('Cuộc trò chuyện còn tiến trình đang chạy hoặc đang chờ. Hãy hủy tiến trình trước rồi mới xóa.'))
      .toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Tồn kho kho-a tuần này?' })).toBeInTheDocument();
  });

  it('không truyền onDeleteConversation thì không có nút xóa', () => {
    renderSidebar();
    expect(screen.queryByRole('button', { name: /Xóa cuộc trò chuyện/ })).not.toBeInTheDocument();
  });
});

describe('hội thoại đang tạm dừng trong sidebar (Spec 045, 02/10/2026)', () => {
  it('mục hội thoại có request tạm dừng hiện "Đã tạm dừng từ <thời gian>"; hội thoại khác không có nhãn', () => {
    const pausedAt = '2026-10-01T09:30:00Z';
    render(
      <MemoryRouter>
        <Sidebar
          currentPage="workspace" onSelectPage={vi.fn()} currentPersona={DEV_PERSONAS[USER]}
          onLogout={vi.fn()} pendingTaskCount={0} agents={[AGENT]}
          conversations={[{ ...conversation('conv-2', '2026-09-28T02:00:00Z', 'Rà soát tồn kho'), paused_at: pausedAt },
            conversation('conv-1', '2026-09-28T01:00:00Z', 'Hỏi chính sách')]}
          conversationsLoading={false} conversationsError={null} onReloadConversations={vi.fn()}
          onNewConversation={vi.fn()} onSelectConversation={vi.fn()}
          isMobileOpen={false} onCloseMobile={vi.fn()} onToggleSidebar={vi.fn()}
        />
      </MemoryRouter>
    );
    fireEvent.click(screen.getByRole('button', { name: /Điều phối rà soát kho/, expanded: false }));
    const labels = screen.getAllByTestId('conversation-paused');
    expect(labels.map((label) => label.textContent)).toEqual([`Đã tạm dừng từ ${formatPausedSince(pausedAt, 'vi')}`]);
    expect(screen.getByRole('button', { name: /Rà soát tồn kho/ })).toContainElement(labels[0]);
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
          currentPage="conversation" onSelectPage={vi.fn()} currentPersona={DEV_PERSONAS[USER]}
          onLogout={vi.fn()} pendingTaskCount={0} agents={[AGENT]}
          conversations={[{ ...conversation('conv-1', '2026-09-28T01:00:00Z', 'Ton kho'), thread_count: 2 },
            conversation('conv-2', '2026-09-28T00:00:00Z', 'Khong giao viec')]}
          conversationsLoading={false} conversationsError={null} onReloadConversations={vi.fn()}
          onNewConversation={vi.fn()} onSelectConversation={vi.fn()} onOpenThread={onOpenThread}
          isMobileOpen={false} onCloseMobile={vi.fn()} onToggleSidebar={vi.fn()}
        />
      </MemoryRouter>
    );
    fireEvent.click(screen.getByRole('button', { name: /Điều phối rà soát kho/, expanded: false }));
    // Chỉ hội thoại có trao đổi mới có nút mở; chưa mở thì chưa tải.
    const toggles = screen.getAllByRole('button', { name: 'Trao đổi giữa agent của cuộc trò chuyện này (2)' });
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

describe('agent ghim trong sidebar (Spec 040)', () => {
  const AGENTS = [
    AGENT,
    { agent_id: 'stock-analyst', name: 'Phân tích số liệu kho', description: '' },
    { agent_id: 'policy-reader', name: 'Đọc quy định kho', description: '' },
  ];

  function PinsProvider({ children }: { children: React.ReactNode }) {
    return <PinnedAgentsContext.Provider value={usePinnedAgentsState(USER)}>{children}</PinnedAgentsContext.Provider>;
  }

  const agentOrder = () => screen.getAllByRole('button', { expanded: false }).map((button) => button.textContent?.trim())
    .filter((text) => AGENTS.some((agent) => agent.name === text));

  it('ghim đưa agent lên đầu danh sách và lưu lên server; bỏ ghim trả về vị trí cũ', async () => {
    let pins: string[] = [];
    const stub = stubFetch((url, init) => {
      if (!url.includes('/agent-pins')) return undefined;
      if (init?.method === 'PUT') pins = (JSON.parse(String(init.body)) as { agent_ids: string[] }).agent_ids;
      return jsonResponse({ agent_ids: pins, max_pins: 5 });
    });
    render(
      <MemoryRouter>
        <PinsProvider>
          <Sidebar
            currentPage="workspace" onSelectPage={vi.fn()} currentPersona={DEV_PERSONAS[USER]}
            onLogout={vi.fn()} pendingTaskCount={0} agents={AGENTS} conversations={[]}
            conversationsLoading={false} conversationsError={null} onReloadConversations={vi.fn()}
            onNewConversation={vi.fn()} onSelectConversation={vi.fn()} isMobileOpen={false} onCloseMobile={vi.fn()} onToggleSidebar={vi.fn()}
          />
        </PinsProvider>
      </MemoryRouter>
    );
    await waitFor(() => expect(stub.callsTo('/agent-pins')).toHaveLength(1));
    expect(agentOrder()).toEqual(['Điều phối rà soát kho', 'Đọc quy định kho', 'Phân tích số liệu kho']);

    fireEvent.click(screen.getByRole('button', { name: 'Ghim Đọc quy định kho lên đầu' }));
    await waitFor(() => expect(agentOrder()).toEqual(['Đọc quy định kho', 'Điều phối rà soát kho', 'Phân tích số liệu kho']));
    await waitFor(() => expect(pins).toEqual(['policy-reader']));
    expect(screen.getByRole('button', { name: 'Bỏ ghim Đọc quy định kho' })).toHaveAttribute('aria-pressed', 'true');

    fireEvent.click(screen.getByRole('button', { name: 'Bỏ ghim Đọc quy định kho' }));
    await waitFor(() => expect(agentOrder()).toEqual(['Điều phối rà soát kho', 'Đọc quy định kho', 'Phân tích số liệu kho']));
    await waitFor(() => expect(pins).toEqual([]));
  });

  it('danh sách agent theo tên: A01…A05 từ trên xuống dù API trả theo mã agent (A03, A04, A05, A01, A02)', () => {
    const byId = ['A03 Hạ tầng sạc', 'A04 Nhu cầu khu vực', 'A05 Cảnh báo đầu ca', 'A01 Quản lý đội xe', 'A02 Tình trạng xe']
      .map((name) => ({ agent_id: `gsm-${name.slice(0, 3).toLowerCase()}`, name, description: '' }));
    stubFetch(() => undefined);
    render(
      <MemoryRouter>
        <Sidebar
          currentPage="workspace" onSelectPage={vi.fn()} currentPersona={DEV_PERSONAS[USER]}
          onLogout={vi.fn()} pendingTaskCount={0} agents={byId} conversations={[]}
          conversationsLoading={false} conversationsError={null} onReloadConversations={vi.fn()}
          onNewConversation={vi.fn()} onSelectConversation={vi.fn()} isMobileOpen={false} onCloseMobile={vi.fn()} onToggleSidebar={vi.fn()}
        />
      </MemoryRouter>
    );
    const shown = screen.getAllByRole('button', { expanded: false }).map((button) => button.textContent?.trim())
      .filter((text) => byId.some((agent) => agent.name === text));
    expect(shown).toEqual(['A01 Quản lý đội xe', 'A02 Tình trạng xe', 'A03 Hạ tầng sạc', 'A04 Nhu cầu khu vực',
      'A05 Cảnh báo đầu ca']);
  });

  it('kéo agent lên vùng ghim thì ghim và lưu lên server, không cần bấm nút ghim', async () => {
    let pins: string[] = [];
    const stub = stubFetch((url, init) => {
      if (!url.includes('/agent-pins')) return undefined;
      if (init?.method === 'PUT') pins = (JSON.parse(String(init.body)) as { agent_ids: string[] }).agent_ids;
      return jsonResponse({ agent_ids: pins, max_pins: 5 });
    });
    render(
      <MemoryRouter>
        <PinsProvider>
          <Sidebar
            currentPage="workspace" onSelectPage={vi.fn()} currentPersona={DEV_PERSONAS[USER]}
            onLogout={vi.fn()} pendingTaskCount={0} agents={AGENTS} conversations={[]}
            conversationsLoading={false} conversationsError={null} onReloadConversations={vi.fn()}
            onNewConversation={vi.fn()} onSelectConversation={vi.fn()} isMobileOpen={false} onCloseMobile={vi.fn()} onToggleSidebar={vi.fn()}
          />
        </PinsProvider>
      </MemoryRouter>
    );
    await waitFor(() => expect(stub.callsTo('/agent-pins')).toHaveLength(1));
    // Chưa ghim gì thì không có vùng ghim; bắt đầu kéo mới hiện vùng thả.
    expect(screen.queryByRole('group', { name: 'Agent đã ghim' })).not.toBeInTheDocument();

    const dataTransfer = { setData: vi.fn(), setDragImage: vi.fn(), effectAllowed: '', dropEffect: '' };
    const row = screen.getAllByRole('button', { expanded: false }).find((button) => button.textContent?.trim() === 'Đọc quy định kho')!;
    expect(row).toHaveAttribute('draggable', 'true');
    fireEvent.dragStart(row, { dataTransfer });
    // Ảnh kéo chỉ là con mascot, không phải cả dòng.
    expect(dataTransfer.setDragImage).toHaveBeenCalledTimes(1);
    // Vùng thả hiện sau dragstart (không đổi DOM trong chính dragstart).
    expect(screen.queryByRole('group', { name: 'Agent đã ghim' })).not.toBeInTheDocument();
    const zone = await screen.findByRole('group', { name: 'Agent đã ghim' });
    expect(zone).toHaveTextContent('Thả agent vào đây để ghim');

    fireEvent.dragOver(zone, { dataTransfer });
    expect(zone).toHaveAttribute('data-drop-active', 'true');
    fireEvent.drop(zone, { dataTransfer });
    fireEvent.dragEnd(row, { dataTransfer });

    await waitFor(() => expect(agentOrder()).toEqual(['Đọc quy định kho', 'Điều phối rà soát kho', 'Phân tích số liệu kho']));
    await waitFor(() => expect(pins).toEqual(['policy-reader']));
    expect(screen.getByRole('button', { name: 'Bỏ ghim Đọc quy định kho' })).toBeInTheDocument();

    // Kéo thẻ đã ghim rồi thả lại trong vùng ghim: vẫn ghim.
    const tile = within(screen.getByRole('group', { name: 'Agent đã ghim' })).getByRole('button', { name: 'Đọc quy định kho' });
    fireEvent.dragStart(tile, { dataTransfer });
    expect(await screen.findByText('Thả ra để bỏ ghim')).toBeInTheDocument();
    const pinZone = screen.getByRole('group', { name: 'Agent đã ghim' });
    fireEvent.dragOver(pinZone, { dataTransfer });
    fireEvent.drop(pinZone, { dataTransfer });
    fireEvent.dragEnd(tile, { dataTransfer });
    expect(pins).toEqual(['policy-reader']);
    expect(screen.queryByText('Thả ra để bỏ ghim')).not.toBeInTheDocument();

    // Kéo ra ngoài vùng ghim (thả ở chỗ khác): bỏ ghim.
    fireEvent.dragStart(tile, { dataTransfer });
    await screen.findByText('Thả ra để bỏ ghim');
    fireEvent.dragEnd(tile, { dataTransfer });
    await waitFor(() => expect(pins).toEqual([]));
    await waitFor(() => expect(agentOrder()).toEqual(['Điều phối rà soát kho', 'Đọc quy định kho', 'Phân tích số liệu kho']));
  });

  it('thả agent vào vùng ghim theo vị trí con trỏ: chèn đúng chỗ và lưu thứ tự', async () => {
    let pins: string[] = [];
    const stub = stubFetch((url, init) => {
      if (!url.includes('/agent-pins')) return undefined;
      if (init?.method === 'PUT') pins = (JSON.parse(String(init.body)) as { agent_ids: string[] }).agent_ids;
      return jsonResponse({ agent_ids: pins, max_pins: 5 });
    });
    render(
      <MemoryRouter>
        <PinsProvider>
          <Sidebar
            currentPage="workspace" onSelectPage={vi.fn()} currentPersona={DEV_PERSONAS[USER]}
            onLogout={vi.fn()} pendingTaskCount={0} agents={AGENTS} conversations={[]}
            conversationsLoading={false} conversationsError={null} onReloadConversations={vi.fn()}
            onNewConversation={vi.fn()} onSelectConversation={vi.fn()} isMobileOpen={false} onCloseMobile={vi.fn()} onToggleSidebar={vi.fn()}
          />
        </PinsProvider>
      </MemoryRouter>
    );
    await waitFor(() => expect(stub.callsTo('/agent-pins')).toHaveLength(1));
    fireEvent.click(screen.getByRole('button', { name: 'Ghim Đọc quy định kho lên đầu' }));
    await waitFor(() => expect(pins).toEqual(['policy-reader']));

    // Con trỏ ở mép trái (jsdom: mọi rect bằng 0) → khe chèn trước thẻ đã ghim, agent mới đứng đầu.
    const dataTransfer = { setData: vi.fn(), setDragImage: vi.fn(), effectAllowed: '', dropEffect: '' };
    const row = screen.getAllByRole('button', { expanded: false }).find((button) => button.textContent?.trim() === 'Phân tích số liệu kho')!;
    fireEvent.dragStart(row, { dataTransfer });
    const zone = screen.getByRole('group', { name: 'Agent đã ghim' });
    // Trạng thái kéo được đặt sau dragstart (không đổi DOM trong chính dragstart).
    await waitFor(() => expect(zone).toHaveClass('outline-dashed'));
    fireEvent.dragOver(zone, { dataTransfer, clientX: 0, clientY: 0 });
    fireEvent.drop(zone, { dataTransfer, clientX: 0, clientY: 0 });
    fireEvent.dragEnd(row, { dataTransfer });
    await waitFor(() => expect(pins).toHaveLength(2));
    expect(pins[1]).toBe('policy-reader');
  });

  it('bấm ghim liên tiếp: lưu nối tiếp theo đúng thứ tự, server giữ lần bấm cuối', async () => {
    let pins: string[] = [];
    const puts: string[][] = [];
    let releaseFirst: () => void = () => {};
    vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      if (!String(input).includes('/agent-pins')) return Promise.resolve(jsonResponse({}, 404));
      if (init?.method !== 'PUT') return Promise.resolve(jsonResponse({ agent_ids: pins, max_pins: 5 }));
      const body = (JSON.parse(String(init.body)) as { agent_ids: string[] }).agent_ids;
      puts.push(body);
      const respond = () => { pins = body; return jsonResponse({ agent_ids: body, max_pins: 5 }); };
      // Lần lưu đầu trả lời chậm: lần lưu sau chỉ được gửi khi lần đầu xong.
      return puts.length === 1 ? new Promise<Response>((resolve) => { releaseFirst = () => resolve(respond()); })
        : Promise.resolve(respond());
    }));
    render(
      <MemoryRouter>
        <PinsProvider>
          <Sidebar
            currentPage="workspace" onSelectPage={vi.fn()} currentPersona={DEV_PERSONAS[USER]}
            onLogout={vi.fn()} pendingTaskCount={0} agents={AGENTS} conversations={[]}
            conversationsLoading={false} conversationsError={null} onReloadConversations={vi.fn()}
            onNewConversation={vi.fn()} onSelectConversation={vi.fn()} isMobileOpen={false} onCloseMobile={vi.fn()} onToggleSidebar={vi.fn()}
          />
        </PinsProvider>
      </MemoryRouter>
    );
    fireEvent.click(await screen.findByRole('button', { name: 'Ghim Đọc quy định kho lên đầu' }));
    await waitFor(() => expect(puts).toHaveLength(1));
    // Bấm tiếp khi lần lưu đầu còn chờ: màn hình đổi ngay nhưng PUT thứ hai chưa được gửi song song.
    fireEvent.click(screen.getByRole('button', { name: 'Ghim Phân tích số liệu kho lên đầu' }));
    expect(agentOrder()).toEqual(['Đọc quy định kho', 'Phân tích số liệu kho', 'Điều phối rà soát kho']);
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(puts).toHaveLength(1);
    releaseFirst();
    await waitFor(() => expect(pins).toEqual(['policy-reader', 'stock-analyst']));
    expect(puts).toEqual([['policy-reader'], ['policy-reader', 'stock-analyst']]);
  });
});

describe('sidebar — danh sách hội thoại đang tải', () => {
  const props = {
    currentPage: 'workspace' as const, onSelectPage: vi.fn(), currentPersona: DEV_PERSONAS[USER],
    onLogout: vi.fn(), pendingTaskCount: 0, conversationsError: null,
    onReloadConversations: vi.fn(), onNewConversation: vi.fn(), onSelectConversation: vi.fn(), isMobileOpen: false, onCloseMobile: vi.fn(), onToggleSidebar: vi.fn(),
  };

  it('chưa có dòng agent: vùng aria-busy với skeleton giữ chỗ danh sách; tải xong thì bỏ chỉ báo', () => {
    const { container, rerender } = render(<MemoryRouter><Sidebar {...props} agents={[]} conversations={[]} conversationsLoading /></MemoryRouter>);
    const busy = container.querySelector('[aria-busy="true"]')!;
    expect(busy).not.toBeNull();
    expect(busy.querySelectorAll('.skeleton')).toHaveLength(4);
    expect(within(busy as HTMLElement).getByText('Đang tải cuộc trò chuyện…')).toHaveClass('sr-only');

    rerender(<MemoryRouter><Sidebar {...props} agents={[AGENT]} conversations={[conversation('conv-1', '2026-09-28T01:00:00Z', 'Tồn kho')]}
      conversationsLoading={false} /></MemoryRouter>);
    expect(container.querySelector('[aria-busy="true"]')).toBeNull();
    expect(container.querySelector('.skeleton')).toBeNull();
  });

  it('dòng agent đã hiện: chỉ chữ role="status" cho trình đọc màn hình, không chiếm chỗ (không đẩy dòng agent, Spec 140 D16)', () => {
    const { container } = render(<MemoryRouter><Sidebar {...props} agents={[AGENT]} conversations={[]} conversationsLoading /></MemoryRouter>);
    const busy = container.querySelector('[aria-busy="true"]')!;
    expect(within(busy as HTMLElement).getByRole('status')).toHaveTextContent('Đang tải cuộc trò chuyện…');
    expect(within(busy as HTMLElement).getByRole('status')).toHaveClass('sr-only');
    expect(container.querySelector('.skeleton')).toBeNull();
  });
});

describe('người có quyền Quản trị trong sidebar', () => {
  const assistant = { agent_id: 'sample-admin-assistant', name: 'Trợ lý quản trị', description: '', can_execute: true };
  const renderSidebar = (showAdmin: boolean, extra: { currentPage?: 'workspace' | 'template'; navPending?: boolean; orgs?: OrgMembership[] } = {}) => render(
    <MemoryRouter>
      <Sidebar orgs={extra.orgs}
        currentPage={extra.currentPage ?? 'workspace'} navPending={extra.navPending} onSelectPage={vi.fn()} currentPersona={DEV_PERSONAS[USER]}
        onLogout={vi.fn()} pendingTaskCount={0} agents={[{ ...AGENT, can_execute: false }, assistant]}
        conversations={[]} conversationsLoading={false} conversationsError={null} onReloadConversations={vi.fn()}
        onNewConversation={vi.fn()} onSelectConversation={vi.fn()} isMobileOpen={false} onCloseMobile={vi.fn()} onToggleSidebar={vi.fn()} showAdmin={showAdmin}
        showSettings showTickets
      />
    </MemoryRouter>
  );
  const navNames = () => within(screen.getByRole('navigation', { name: 'Điều hướng chính' })).getAllByRole('button').map((button) => button.textContent?.trim());

  it('showAdmin: Tổng quan, Template, Thư viện, Quản trị, Tickets (Cài đặt ở menu tài khoản); không Trang chính, Công việc, Agent, Thành viên, Telegram', () => {
    renderSidebar(true);
    expect(navNames()).toEqual(['Tổng quan', 'Template', 'Thư viện', 'Quản trị', 'Tickets']);
  });

  it('đang ở space (Spec 162): không có mục Thư viện', () => {
    renderSidebar(true, { orgs: [
      { org_id: 'org-root', name: 'Trường gốc', parent_org_id: null, current: false },
      { org_id: 'org-space', name: 'Lớp 10A', parent_org_id: 'org-root', current: true },
    ] });
    expect(navNames()).toEqual(['Tổng quan', 'Template', 'Quản trị', 'Tickets']);
  });

  it('trang Template: vẫn có khối hội thoại với trợ lý quản trị', () => {
    renderSidebar(true, { currentPage: 'template' });
    expect(screen.getByRole('region', { name: 'Agent & cuộc trò chuyện' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Trợ lý quản trị/, expanded: false })).toBeInTheDocument();
  });

  it('chưa biết quyền Quản trị (navPending): khung chờ thay cho mục điều hướng, không nháy menu người dùng thường', () => {
    renderSidebar(false, { navPending: true });
    const nav = screen.getByRole('navigation', { name: 'Điều hướng chính' });
    expect(nav).toHaveAttribute('aria-busy', 'true');
    expect(within(nav).queryAllByRole('button')).toHaveLength(0);
  });

  it('showAdmin: vẫn có khối hội thoại với trợ lý quản trị (agent chạy được), không có agent khác', () => {
    renderSidebar(true);
    expect(screen.getByRole('button', { name: /Trợ lý quản trị/, expanded: false })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Điều phối rà soát kho/ })).not.toBeInTheDocument();
  });

  it('người dùng thường: đủ các mục (có Công việc), khối hội thoại chỉ gồm agent có can_execute (F9)', () => {
    renderSidebar(false);
    expect(navNames()).toEqual(expect.arrayContaining(['Công việc', 'Thành viên']));
    expect(navNames()).not.toContain('Cài đặt');
    expect(navNames()).not.toContain('Telegram');
    expect(screen.getByRole('button', { name: /Trợ lý quản trị/, expanded: false })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Điều phối rà soát kho/ })).not.toBeInTheDocument();
  });
});

describe('sidebar thu gọn (thanh 64px)', () => {
  afterEach(() => { toggleSidebarCollapsed(); window.localStorage.removeItem('cai.sidebar.collapsed'); });

  it('cùng giao diện đầy đủ, chỉ ẩn chữ: menu giữ thứ tự (Cài đặt ở menu tài khoản), tooltip theo data-rail-tip; bấm mascot mở cuộc trò chuyện mới nhất', () => {
    const latest = conversation('conv-2', '2026-09-28T02:00:00Z', 'Mới');
    const onSelectConversation = vi.fn();
    const onToggleSidebar = vi.fn();
    toggleSidebarCollapsed();
    render(
      <MemoryRouter>
        <Sidebar
          currentPage="tasks" onSelectPage={vi.fn()} currentPersona={DEV_PERSONAS[USER]}
          onLogout={vi.fn()} pendingTaskCount={2} agents={[AGENT]}
          conversations={[conversation('conv-1', '2026-09-28T01:00:00Z', 'Cũ'), latest]}
          conversationsLoading={false} conversationsError={null} onReloadConversations={vi.fn()}
          onNewConversation={vi.fn()} onSelectConversation={onSelectConversation}
          isMobileOpen={false} onCloseMobile={vi.fn()} onToggleSidebar={onToggleSidebar} showSettings
        />
      </MemoryRouter>
    );
    expect(document.querySelector('aside.sidebar')).toHaveClass('sidebar-collapsed');
    const nav = screen.getByRole('navigation', { name: 'Điều hướng chính' });
    expect(within(nav).getAllByRole('button').map((button) => button.dataset.railTip))
      .toEqual(['Trang chính', 'Cần bạn xử lý', 'Công việc (2)', 'Hoạt động', 'Thành viên']);
    // Chữ chỉ ẩn bằng CSS: tên vẫn đọc được.
    expect(within(nav).getByRole('button', { name: /^Công việc/ })).toHaveAttribute('aria-current', 'page');

    // Khi thu gọn, bấm dòng agent không mở danh sách mà vào thẳng cuộc trò chuyện mới nhất; không kéo để ghim.
    const row = screen.getByRole('button', { name: /^Điều phối rà soát kho/ });
    expect(row).not.toHaveAttribute('aria-expanded');
    expect(row).toHaveAttribute('draggable', 'false');
    expect(row.dataset.railTip).toBe('Điều phối rà soát kho');
    fireEvent.click(row);
    expect(onSelectConversation).toHaveBeenCalledWith(latest);
    expect(screen.queryByRole('button', { name: 'Mới' })).toBeNull();

    fireEvent.pointerOver(row);
    expect(screen.getByRole('tooltip')).toHaveTextContent('Điều phối rà soát kho');
    fireEvent.click(screen.getByRole('button', { name: 'Hiện thanh bên' }));
    expect(onToggleSidebar).toHaveBeenCalled();
  });
});

describe('menu tài khoản ở chân sidebar', () => {
  function renderSidebar(extra: { showSettings?: boolean; orgs?: OrgMembership[]; onSwitchOrg?: (org: string) => void } = {}) {
    const onLogout = vi.fn();
    const onSelectPage = vi.fn();
    const onSendFeedback = vi.fn();
    render(
      <MemoryRouter>
        <Sidebar
          currentPage="workspace" onSelectPage={onSelectPage} currentPersona={DEV_PERSONAS[USER]}
          onLogout={onLogout} pendingTaskCount={0} agents={[AGENT]} conversations={[]}
          conversationsLoading={false} conversationsError={null} onReloadConversations={vi.fn()}
          onNewConversation={vi.fn()} onSelectConversation={vi.fn()}
          isMobileOpen={false} onCloseMobile={vi.fn()} onToggleSidebar={vi.fn()} showSettings={extra.showSettings}
          orgs={extra.orgs} onSwitchOrg={extra.onSwitchOrg} onSendFeedback={onSendFeedback}
        />
      </MemoryRouter>
    );
    return { onLogout, onSelectPage, onSendFeedback };
  }
  const accountButton = () => screen.getByRole('button', { name: new RegExp(`^Tài khoản: ${DEV_PERSONAS[USER].full}`) });

  it('không còn nút Đăng xuất đứng riêng; menu tài khoản có Cài đặt, Trợ giúp, Gửi góp ý (Spec 140 §7) và Đăng xuất', () => {
    const { onLogout, onSelectPage, onSendFeedback } = renderSidebar({ showSettings: true });
    expect(screen.queryByRole('button', { name: 'Đăng xuất' })).toBeNull();
    expect(accountButton()).toHaveAttribute('aria-expanded', 'false');

    fireEvent.click(accountButton());
    const menu = screen.getByRole('menu');
    expect(accountButton()).toHaveAttribute('aria-expanded', 'true');
    expect(within(menu).getAllByRole('menuitem').map((item) => item.textContent)).toEqual(
      ['Cài đặt', 'Trợ giúp', 'Gửi góp ý', 'Đăng xuất']);
    expect(within(menu).getAllByRole('menuitem')[0]).toHaveFocus();

    fireEvent.click(within(menu).getByRole('menuitem', { name: 'Cài đặt' }));
    expect(onSelectPage).toHaveBeenCalledWith('settings');
    expect(screen.queryByRole('menu')).toBeNull();

    fireEvent.click(accountButton());
    fireEvent.click(screen.getByRole('menuitem', { name: 'Trợ giúp' }));
    expect(onSelectPage).toHaveBeenCalledWith('help');
    fireEvent.click(accountButton());
    fireEvent.click(screen.getByRole('menuitem', { name: 'Gửi góp ý' }));
    expect(onSendFeedback).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('menu')).toBeNull();

    fireEvent.click(accountButton());
    fireEvent.click(screen.getByRole('menuitem', { name: 'Đăng xuất' }));
    expect(onLogout).toHaveBeenCalledTimes(1);
  });

  it('Esc đóng menu và trả focus về nút; mũi tên chuyển mục và quay vòng', () => {
    renderSidebar({ showSettings: true });
    fireEvent.click(accountButton());
    const items = within(screen.getByRole('menu')).getAllByRole('menuitem');
    fireEvent.keyDown(items[0], { key: 'ArrowDown' });
    expect(items[1]).toHaveFocus();
    fireEvent.keyDown(items[1], { key: 'End' });
    expect(items[items.length - 1]).toHaveFocus();
    fireEvent.keyDown(items[items.length - 1], { key: 'ArrowDown' });
    expect(items[0]).toHaveFocus();
    fireEvent.keyDown(items[0], { key: 'ArrowUp' });
    expect(items[items.length - 1]).toHaveFocus();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('menu')).toBeNull();
    expect(accountButton()).toHaveFocus();
  });

  it('không có quyền Cài đặt thì menu không có mục Cài đặt', () => {
    renderSidebar();
    fireEvent.click(accountButton());
    expect(within(screen.getByRole('menu')).getAllByRole('menuitem').map((item) => item.textContent)).toEqual(
      ['Trợ giúp', 'Gửi góp ý', 'Đăng xuất']);
  });

  it('người ở nhiều org (Spec 087 §7): menu có nhóm chọn org, org đang chọn được đánh dấu; bấm org khác thì chuyển', () => {
    const onSwitchOrg = vi.fn();
    renderSidebar({
      onSwitchOrg,
      orgs: [
        { org_id: 'org-root', name: 'Trường gốc', parent_org_id: null, current: true },
        { org_id: 'org-space', name: 'Lớp 10A', parent_org_id: 'org-root', current: false },
      ],
    });
    expect(accountButton()).toHaveTextContent('Trường gốc');
    fireEvent.click(accountButton());
    const group = within(screen.getByRole('menu')).getByRole('group', { name: 'Không gian làm việc' });
    const radios = within(group).getAllByRole('menuitemradio');
    expect(radios.map((item) => [item.textContent, item.getAttribute('aria-checked')]))
      .toEqual([['Trường gốc', 'true'], ['Lớp 10ASpace', 'false']]);
    expect(radios[0]).toHaveFocus();

    fireEvent.click(radios[0]);
    expect(onSwitchOrg).not.toHaveBeenCalled();
    fireEvent.click(accountButton());
    fireEvent.click(screen.getByRole('menuitemradio', { name: /Lớp 10A/ }));
    expect(onSwitchOrg).toHaveBeenCalledWith('org-space');
    expect(screen.queryByRole('menu')).toBeNull();
  });

  it('chỉ ở một org thì không có nhóm chọn org', () => {
    renderSidebar({ onSwitchOrg: vi.fn(), orgs: [{ org_id: 'org-root', name: 'Trường gốc', parent_org_id: null, current: true }] });
    expect(accountButton()).not.toHaveTextContent('Trường gốc');
    fireEvent.click(accountButton());
    expect(screen.queryByRole('menuitemradio')).toBeNull();
  });
});
