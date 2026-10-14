import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import i18n, { changeLanguage } from '.';
import { en } from './locales/en';
import { vi as viLocale } from './locales/vi';
import type { MemberView, Message, RequestView, RunView } from '../api/client';
import { DEV_PERSONAS } from '../api/identities';
import { jsonResponse, stubFetch } from '../test/apiStub';
import { MANAGER, WithDirectory, directoryValue } from '../test/fixtures';
import { ConversationView } from '../components/workspace/ConversationView';
import { MembersView } from '../components/workspace/MembersView';

/**
 * Màn Thành viên (hồ sơ agent + tab Cấu hình) và Hội thoại (kể cả bảng Tiến độ/Đầu ra/Ngữ cảnh) ở tiếng Anh: không thiếu key, không còn
 * chữ tiếng Việt viết cứng. Dữ liệu fixture là ASCII để mọi chữ có dấu còn lại chỉ có thể đến từ UI.
 */
const VIETNAMESE = /[àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ]/i;
const AGENT = 'sample-orchestrator';

function leafKeys(value: unknown, prefix = ''): string[] {
  if (typeof value === 'string') return [prefix];
  return Object.entries(value as Record<string, unknown>).flatMap(([key, child]) =>
    leafKeys(child, prefix ? `${prefix}.${key}` : key));
}

/** Mọi chữ người dùng thấy/nghe: text node, aria-label, title, placeholder. */
function visibleStrings(root: HTMLElement): string[] {
  const attributes = [...root.querySelectorAll('[aria-label],[title],[placeholder]')].flatMap((element) =>
    ['aria-label', 'title', 'placeholder'].map((name) => element.getAttribute(name) ?? ''));
  return [root.textContent ?? '', ...attributes].filter(Boolean);
}

function expectNoVietnamese(root: HTMLElement) {
  const offending = visibleStrings(root).filter((text) => VIETNAMESE.test(text));
  expect(offending).toEqual([]);
}

const missing = vi.fn();
beforeEach(async () => {
  missing.mockClear();
  i18n.options.saveMissing = true;
  i18n.options.missingKeyHandler = (_lngs, _ns, key) => missing(key);
  await changeLanguage('en');
});
afterEach(async () => {
  i18n.options.saveMissing = false;
  i18n.options.missingKeyHandler = false;
  await changeLanguage('vi');
});

describe('i18n các màn chính', () => {
  it('vi và en có cùng tập key', () => {
    expect(leafKeys(en).sort()).toEqual(leafKeys(viLocale).sort());
  });

  it('Thành viên: hồ sơ agent + tab Cấu hình ở tiếng Anh không có chữ tiếng Việt viết cứng', async () => {
    const agent = { agent_id: 'stock-analyst', name: 'Stock analyst', description: 'Reads metrics', role: 'Specialist',
      applied_revision: 1, pending_revision: null, disabled: false };
    const config = {
      ...agent, version: 1, template_version: 1, instructions: 'Use tools.', model_ref: 'model-a', model_catalog: ['model-a'],
      model_labels: {}, delegate_agent_ids: [], tool_ids: [], tool_catalog: [], skill_ids: [], skill_catalog: [],
    };
    const member = { member_id: 'stock-analyst', kind: 'agent', display_name: 'Stock analyst', position: 'Specialist',
      responsibilities: 'Reads metrics', role_ids: [], reports_to: null, supervisor_ref: MANAGER, availability: 'available',
      disabled: false } as MemberView;
    stubFetch((url) => {
      if (url.includes('/agents/stock-analyst/configuration')) return jsonResponse(config);
      if (url.includes('/agents/stock-analyst/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      if (url.includes('/members/stock-analyst')) return jsonResponse(member);
      if (url.includes('/members')) return jsonResponse({ items: [member], next_cursor: null });
      return undefined;
    });
    const { container } = render(
      <WithDirectory value={directoryValue({ members: new Map([[member.member_id, member]]), agents: [{ agent_id: 'stock-analyst', name: 'Stock analyst', description: 'Reads metrics' }] })}>
        <MembersView devUser={MANAGER} selectedMemberId={null} onSelectMember={vi.fn()}
          configureRequest={{ agentId: 'stock-analyst', seq: 1 }} />
      </WithDirectory>
    );
    await screen.findByRole('form', { name: 'Edit agent configuration' });
    for (const tab of ['Overview', 'Configuration', 'Memory']) expect(screen.getByRole('tab', { name: tab })).toBeInTheDocument();
    for (const label of ['Agent name', 'Expertise', 'Description', 'Delegates to']) {
      expect(screen.getAllByText(label).length).toBeGreaterThan(0);
    }
    for (const name of ['Save and apply', 'Discard changes', 'Disable agent']) {
      expect(screen.getByRole('button', { name })).toBeInTheDocument();
    }
    expectNoVietnamese(container);
    expect(missing).not.toHaveBeenCalled();
  });

  it('Hội thoại trống (agent đích, câu chào, khung soạn tin) ở tiếng Anh', () => {
    // Câu chào có tên agent (dữ liệu, không phải chữ giao diện): đặt tên tiếng Anh cho cả danh bạ thành viên.
    const members = new Map(directoryValue().members);
    members.set(AGENT, { ...members.get(AGENT)!, display_name: 'Coordinator' });
    const { container } = render(
      <WithDirectory value={directoryValue({ members, agents: [{ agent_id: AGENT, name: 'Coordinator', description: 'x' }] })}>
        <ConversationView {...conversationProps({ conversation: null })} />
      </WithDirectory>
    );
    expect(screen.getByPlaceholderText('Type your message')).toBeInTheDocument();
    expectNoVietnamese(container);
    expect(missing).not.toHaveBeenCalled();
  });

  it('Hội thoại có run đang chờ + bảng Tiến độ/Đầu ra/Ngữ cảnh ở tiếng Anh', () => {
    const child: RunView = run({ run_id: 'run-child', agent_ref: 'stock-analyst', status: 'running' });
    const root: RunView = run({ run_id: 'run-1', status: 'waiting_human', wait_reason: 'input', wait_id: 'run-1:input:1',
      wait_revision: 1, child_refs: ['run-child'] });
    const request = { request_id: 'req-1', conversation_id: 'conv-1', requester_id: MANAGER, status: 'active',
      target_agent_id: AGENT, enqueue_sequence: 1, version: 1, run_id: 'run-1' } as RequestView;
    const history = [
      { message_id: 'm1', conversation_id: 'conv-1', author_ref: MANAGER, text: 'Check warehouse A',
        created_at: '2026-09-25T00:00:00Z', sequence: 1, source_refs: [], request_id: 'req-1', run_id: null },
      { message_id: 'm2', conversation_id: 'conv-1', author_ref: AGENT, text: 'Which warehouse window?',
        created_at: '2026-09-25T00:00:01Z', sequence: 2, source_refs: [], request_id: 'req-1', run_id: 'run-1' },
    ] as Message[];
    const { container } = render(
      <WithDirectory value={directoryValue({ members: new Map(), agents: [] })}>
        <ConversationView {...conversationProps({ history, requests: [request], runs: { 'run-1': root, 'run-child': child } })} />
      </WithDirectory>
    );
    fireEvent.click(screen.getByRole('button', { name: 'Show progress panel' }));
    const panel = screen.getByRole('complementary', { name: 'Progress, outputs and context' });
    for (const title of ['Progress', 'Outputs', 'Context', 'Participating agents']) {
      expect(panel).toHaveTextContent(title);
    }
    expect(screen.getByRole('button', { name: 'Reply to agent' })).toBeInTheDocument();
    expectNoVietnamese(container);
    expect(missing).not.toHaveBeenCalled();
  });
});

function run(overrides: Partial<RunView>): RunView {
  return {
    run_id: 'run-1', status: 'running', wait_reason: null, wait_id: null, wait_revision: null, proposal_id: null,
    agent_ref: AGENT, child_refs: [], output_refs: [], version: 1, has_debate: false, ...overrides,
  } as RunView;
}

function conversationProps(overrides: Partial<React.ComponentProps<typeof ConversationView>>) {
  return {
    conversation: { conversation_id: 'conv-1', target_agent_id: AGENT, created_at: '2026-09-25T00:00:00Z', version: 1 },
    targetAgentId: AGENT, history: [], outbox: [], requests: [], runs: {},
    sending: false, replyPending: false, error: null, polling: false, pollExhausted: false,
    onResumePolling: vi.fn(), onSendMessage: vi.fn(), onOpenApproval: vi.fn(), onReply: vi.fn(),
    currentPersona: { ...DEV_PERSONAS[MANAGER], full: 'Sample manager' }, ...overrides,
  } as React.ComponentProps<typeof ConversationView>;
}
