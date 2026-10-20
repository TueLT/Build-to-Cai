import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { AdminAssistantContext, AskAssistantButton, NewOrgSetupCard } from './adminAssistant';
import { WithDirectory, directoryValue } from '../../test/fixtures';
import type { AgentOption } from '../../api/useDirectory';
import { jsonResponse } from '../../test/apiStub';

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

describe('NewOrgSetupCard (Spec 089)', () => {
  const ASSISTANT: AgentOption = { agent_id: 'admin-assistant', name: 'Admin assistant', description: 'Trợ lý quản trị', administers_template: true };
  const OTHER: AgentOption = { agent_id: 'sales', name: 'Bán hàng', description: 'Bán hàng', administers_template: false };

  function renderCard(agents: AgentOption[], ask = vi.fn(), withAssistant = true) {
    render(
      <MemoryRouter initialEntries={['/overview']}>
        <WithDirectory value={directoryValue({ agents })}>
          <AdminAssistantContext.Provider value={withAssistant ? { agentId: 'admin-assistant', name: 'Admin assistant', ask } : null}>
            <Routes>
              <Route path="/overview" element={<NewOrgSetupCard />} />
              <Route path="/template" element={<p>Trang Template</p>} />
            </Routes>
          </AdminAssistantContext.Provider>
        </WithDirectory>
      </MemoryRouter>,
    );
    return ask;
  }

  it('org chỉ có trợ lý quản trị: hiện thẻ, nút chính gửi câu mở đầu cho trợ lý', () => {
    const ask = renderCard([ASSISTANT]);
    expect(screen.getByRole('region', { name: 'Dựng tổ chức của bạn' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Trò chuyện với Admin assistant' }));
    expect(ask).toHaveBeenCalledWith('Tổ chức của tôi vừa được tạo. Giúp tôi dựng Template từ đầu.');
  });

  it('nút phụ mở trang Template', () => {
    renderCard([ASSISTANT]);
    fireEvent.click(screen.getByRole('button', { name: 'Tự thiết lập trong Template' }));
    expect(screen.getByText('Trang Template')).toBeInTheDocument();
  });

  it('có agent thứ hai, hoặc viewer không có trợ lý: không hiện', () => {
    renderCard([ASSISTANT, OTHER]);
    expect(screen.queryByRole('region', { name: 'Dựng tổ chức của bạn' })).not.toBeInTheDocument();
  });

  it('org gốc đã có space hoặc Template làm việc (Spec 087 §11): không hiện; org mới (một Template, chưa space): hiện', async () => {
    const view = (items: unknown[], templates: string[]) => ({
      items, people: [],
      templates: templates.map((id) => ({ template_id: id, name: id, latest_version: 1, versions: [1], slots: [], roles: [] })),
    });
    for (const [data, shown] of [[view([], ['green-sm', 'green_sm_fleet']), false], [view([{ org_id: 'x' }], ['green-sm']), false],
      [view([], ['new']), true]] as const) {
      vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(data)));
      const { unmount } = render(
        <MemoryRouter initialEntries={['/overview']}>
          <WithDirectory value={directoryValue({ agents: [ASSISTANT] })}>
            <AdminAssistantContext.Provider value={{ agentId: 'admin-assistant', name: 'Admin assistant', ask: vi.fn() }}>
              <Routes><Route path="/overview" element={<NewOrgSetupCard devUser={`user-${String(shown)}-${data.templates.length}`} />} /></Routes>
            </AdminAssistantContext.Provider>
          </WithDirectory>
        </MemoryRouter>,
      );
      if (shown) expect(await screen.findByRole('region', { name: 'Dựng tổ chức của bạn' })).toBeInTheDocument();
      else await waitFor(() => expect(fetch).toHaveBeenCalled());
      expect(screen.queryByRole('region', { name: 'Dựng tổ chức của bạn' }) !== null).toBe(shown);
      unmount();
      vi.unstubAllGlobals();
    }
  });

  it('viewer không chạy được trợ lý (context rỗng): không hiện', () => {
    renderCard([ASSISTANT], vi.fn(), false);
    expect(screen.queryByRole('region', { name: 'Dựng tổ chức của bạn' })).not.toBeInTheDocument();
  });
});
