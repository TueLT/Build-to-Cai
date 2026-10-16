import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { DirectoryContext, EMPTY_DIRECTORY, type AgentOption } from '../../api/useDirectory';
import { Markdown } from '../common/Markdown';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { EntityChipsProvider, EntityChipsScope, ProposedChip } from './EntityChips';
import { OpenAgentProfileProvider } from './agentProfileLink';

const AGENTS: AgentOption[] = [
  { agent_id: 'gsm-a02', name: 'A02 Tình trạng xe', description: 'Theo dõi tình trạng xe' },
  { agent_id: 'sub-agent-1', name: 'Trợ lý phụ', description: '' },
];

function Where() {
  const location = useLocation();
  return <div data-testid="where">{location.pathname}|{JSON.stringify(location.state ?? null)}</div>;
}

function setup(text: string, { templateAccess = false, onOpen = vi.fn() } = {}) {
  stubFetch((url) => {
    if (url.includes('/admin/template-config')) {
      return jsonResponse({ content: { skills: [{ skill_id: 'stock-review', name: 'Rà tồn kho', description: 'Rà tồn kho tuần' }] } });
    }
    if (url.includes('/tickets')) return jsonResponse({ items: [], can_create: true, can_manage: false });
    return undefined;
  });
  render(
    <MemoryRouter>
      <DirectoryContext.Provider value={{ ...EMPTY_DIRECTORY, agents: AGENTS }}>
        <EntityChipsProvider devUser="user-admin" templateAccess={templateAccess}>
          <OpenAgentProfileProvider onOpen={onOpen}>
            <Markdown>{text}</Markdown>
            <Where />
          </OpenAgentProfileProvider>
        </EntityChipsProvider>
      </DirectoryContext.Provider>
    </MemoryRouter>,
  );
  return { onOpen };
}

describe('chip trong chữ của agent (Spec 082) và link cai: (Spec 083)', () => {
  it('tên agent (id, tên hiển thị, mã ngắn) thành chip mở hồ sơ agent', () => {
    const { onOpen } = setup('sub-agent-1 nhận việc từ A02; hỏi A02 Tình trạng xe nếu cần.');
    const chips = screen.getAllByTestId('entity-chip');
    expect(chips.map((chip) => chip.getAttribute('data-entity'))).toEqual(['agent:sub-agent-1', 'agent:gsm-a02', 'agent:gsm-a02']);
    // Chữ là id → hiện tên hiển thị.
    expect(chips[0]).toHaveTextContent('Trợ lý phụ');
    expect(chips[1]).toHaveTextContent('A02');
    fireEvent.click(chips[2]);
    expect(onOpen).toHaveBeenCalledWith('gsm-a02');
  });

  it('không có hàm mở hồ sơ thì chip agent chỉ là nhãn', () => {
    setup('Giao cho A02.', { onOpen: null as never });
    const chip = screen.getByTestId('entity-chip');
    expect(chip.tagName).toBe('SPAN');
  });

  it('skill thành chip chỉ khi viewer vào được Template; bấm mở đúng skill', async () => {
    setup('Agent sẽ dùng skill `stock-review`.', { templateAccess: true });
    const chip = await screen.findByRole('button', { name: /stock-review/ });
    fireEvent.click(chip);
    expect(screen.getByTestId('where')).toHaveTextContent('/template|');
    expect(screen.getByTestId('where')).toHaveTextContent('"focusSkill":"stock-review"');
  });

  it('không vào được Template: skill là chữ thường', () => {
    setup('Agent sẽ dùng skill stock-review.');
    expect(screen.queryByTestId('entity-chip')).toBeNull();
  });

  it('T-n thành chip ticket khi viewer dùng được Tickets', async () => {
    setup('Đã tạo T-14.');
    fireEvent.click(await screen.findByRole('button', { name: 'T-14' }));
    expect(screen.getByTestId('where')).toHaveTextContent('/tickets/14|null');
  });

  it('link cai: thành chip điều hướng trong app; đích lạ chỉ còn nhãn; link ngoài vẫn mở tab mới', () => {
    setup('Mở [tab Role](cai:page/admin/roles), [trang lạ](cai:page/secret) và [tài liệu](https://example.test/doc).');
    fireEvent.click(screen.getByRole('button', { name: 'tab Role' }));
    expect(screen.getByTestId('where')).toHaveTextContent('/admin|');
    expect(screen.getByTestId('where')).toHaveTextContent('"adminTab":"roles"');
    expect(screen.getAllByTestId('entity-chip')).toHaveLength(1);
    expect(screen.getByText(/trang lạ/).closest('a')).toBeNull();
    expect(screen.getByRole('link', { name: 'tài liệu' })).toHaveAttribute('target', '_blank');
  });

  it('không có provider: link cai: chỉ còn nhãn, tên agent là chữ thường', () => {
    const { container } = render(<Markdown>{'Xem [ticket](cai:ticket/3) của A02.'}</Markdown>);
    expect(container.querySelector('a, button')).toBeNull();
    expect(container).toHaveTextContent('Xem ticket của A02.');
    expect(screen.queryByTestId('entity-chip')).toBeNull();
  });

  it('khối code giữ nguyên; code trong dòng chỉ thành chip khi đúng bằng token', () => {
    setup('```\nA02\n```\n\n`A02 chạy` và `A02`');
    expect(screen.getByTestId('code-block')).toHaveTextContent('A02');
    expect(within(screen.getByTestId('code-block')).queryByTestId('entity-chip')).toBeNull();
    expect(screen.getAllByTestId('entity-chip')).toHaveLength(1);
    expect(screen.getByText('A02 chạy', { selector: 'code' })).toBeInTheDocument();
  });

  it('phạm vi hội thoại: agent đề xuất viền đứt, agent thật cùng id thắng', () => {
    const onClick = vi.fn();
    const entity = { proposalId: 'prop-1', section: 'agents' as const, id: 'new-agent-1', name: 'Trợ lý kho', yaml: '' };
    stubFetch(() => jsonResponse({ items: [], can_create: false, can_manage: false }));
    render(
      <MemoryRouter>
        <DirectoryContext.Provider value={{ ...EMPTY_DIRECTORY, agents: AGENTS }}>
          <EntityChipsProvider devUser="user-admin" templateAccess={false}>
            <EntityChipsScope
              tokens={[{ token: 'new-agent-1', ref: 'proposed:agents:new-agent-1' }, { token: 'sub-agent-1', ref: 'proposed:agents:sub-agent-1' }]}
              render={(ref, text) => (ref.startsWith('proposed:')
                ? <ProposedChip entity={{ ...entity, id: ref.split(':')[2] }} text={text} onClick={onClick} /> : undefined)}>
              <Markdown>{'new-agent-1 sẽ giao việc cho sub-agent-1.'}</Markdown>
            </EntityChipsScope>
          </EntityChipsProvider>
        </DirectoryContext.Provider>
      </MemoryRouter>,
    );
    const [proposed, real] = screen.getAllByTestId('entity-chip');
    expect(proposed).toHaveClass('proposed');
    expect(proposed).toHaveTextContent('Trợ lý kho');
    expect(proposed).toHaveAttribute('title', 'Đề xuất, chưa tạo: Trợ lý kho');
    fireEvent.click(proposed);
    expect(onClick).toHaveBeenCalled();
    expect(real).not.toHaveClass('proposed');
    expect(real).toHaveAttribute('data-entity', 'agent:sub-agent-1');
  });
});
