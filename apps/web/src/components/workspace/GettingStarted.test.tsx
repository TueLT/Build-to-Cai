import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApprovalModeContext, useApprovalMode, type ApprovalModeState } from '../../api/useApprovalMode';
import type { ConversationView } from '../../api/client';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { AGENTS, MANAGER, WithDirectory, directoryValue, task } from '../../test/fixtures';
import { GettingStarted } from './GettingStarted';

/** Spec 140 §1 (D3, D19; ON-2, ON-3, ON-5): thẻ "Bắt đầu" tính bước từ dữ liệu thật, ẩn được, tự ẩn khi xong. */
function connectorsView(status: 'connected' | 'not_connected' | null) {
  return {
    template_version: 1, subject: MANAGER, expected_email: null,
    items: status ? [{ connector_id: 'google-personal', name: 'Google', description: '', risk_tier: 'RX', enabled: true,
      tool_ids: [], account: { kind: 'user', status, accounts: [] } }] : [],
  };
}

function Prefs({ version, children }: { version: number; children: React.ReactNode }) {
  const base = useApprovalMode();
  const value: ApprovalModeState = { ...base, loaded: true, version };
  return <ApprovalModeContext.Provider value={value}>{children}</ApprovalModeContext.Provider>;
}

function renderCard({ version = 0, connector = 'not_connected' as 'connected' | 'not_connected' | null,
  conversations = [] as ConversationView[], tasks = [task({ task_id: 't1' })], agents = AGENTS } = {}) {
  stubFetch((url) => (url.endsWith('/connectors/my') ? jsonResponse(connectorsView(connector)) : undefined));
  const onStartWithAgent = vi.fn();
  render(
    <MemoryRouter initialEntries={['/workspace']}>
      <WithDirectory value={directoryValue({ agents })}>
        <Prefs version={version}>
          <Routes>
            <Route path="/workspace" element={<GettingStarted devUser={MANAGER} conversations={conversations} tasks={tasks}
              onStartWithAgent={onStartWithAgent} />} />
            <Route path="*" element={<p>đã chuyển trang</p>} />
          </Routes>
        </Prefs>
      </WithDirectory>
    </MemoryRouter>,
  );
  return { onStartWithAgent };
}

beforeEach(() => { window.localStorage.clear(); });

describe('GettingStarted', () => {
  it('gặp đội: mỗi agent một nút mở hội thoại; các bước chưa làm có nút đi tới chỗ làm', async () => {
    const { onStartWithAgent } = renderCard();
    const card = await screen.findByRole('region', { name: 'Bắt đầu với cAI' });
    expect(within(card).getByText('Đã xong 0/4 bước')).toBeInTheDocument();
    fireEvent.click(within(card).getByRole('button', { name: `Bắt đầu với ${AGENTS[1].name}` }));
    expect(onStartWithAgent).toHaveBeenCalledWith(AGENTS[1].agent_id);
    fireEvent.click(within(card).getByRole('button', { name: /^Chọn/ }));
    expect(await screen.findByText('đã chuyển trang')).toBeInTheDocument();
  });

  it('agent có gợi ý mở đầu đứng đầu đội; "Giao việc" mở agent đó', async () => {
    const { onStartWithAgent } = renderCard({ agents: [AGENTS[0], { ...AGENTS[1], starters: ['Tuần này bán thế nào?'] }] });
    const card = await screen.findByRole('region', { name: 'Bắt đầu với cAI' });
    const starts = within(card).getAllByRole('button', { name: /^Bắt đầu với / });
    expect(starts.map((button) => button.getAttribute('aria-label')))
      .toEqual([`Bắt đầu với ${AGENTS[1].name}`, `Bắt đầu với ${AGENTS[0].name}`]);
    fireEvent.click(within(card).getByRole('button', { name: /^Giao việc/ }));
    expect(onStartWithAgent).toHaveBeenCalledWith(AGENTS[1].agent_id);
  });

  it('bước xong theo dữ liệu thật; danh mục không có connector cá nhân thì bỏ bước kết nối', async () => {
    renderCard({ version: 3, connector: null, conversations: [{ conversation_id: 'c1' } as ConversationView] });
    const card = await screen.findByRole('region', { name: 'Bắt đầu với cAI' });
    expect(within(card).getByText('Đã xong 2/3 bước')).toBeInTheDocument();
    expect(within(card).queryByText(/Kết nối tài khoản/)).toBeNull();
    expect(within(card).getByText('Giao việc đầu tiên cho một agent')).toHaveTextContent('(đã xong)');
  });

  it('xong mọi bước thì không hiện', async () => {
    renderCard({ version: 1, connector: 'connected', conversations: [{ conversation_id: 'c1' } as ConversationView],
      tasks: [task({ task_id: 't1', status: 'completed' })] });
    // Đợi danh mục connector về (thẻ chỉ vẽ khi đủ dữ liệu) rồi mới kết luận.
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 50)); });
    expect(screen.queryByRole('region', { name: 'Bắt đầu với cAI' })).toBeNull();
  });

  it('bấm Ẩn thì thẻ biến mất và không hiện lại lần sau', async () => {
    renderCard();
    fireEvent.click(await screen.findByRole('button', { name: 'Ẩn thẻ Bắt đầu' }));
    expect(screen.queryByRole('region', { name: 'Bắt đầu với cAI' })).toBeNull();
    expect(window.localStorage.getItem(`cai.gettingStarted.hidden.${MANAGER}`)).toBe('1');
  });
});
