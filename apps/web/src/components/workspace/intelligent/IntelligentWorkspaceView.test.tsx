import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import type { WorkspaceView } from '../../../api/client';
import { jsonResponse, stubFetch } from '../../../test/apiStub';
import { MANAGER, WithDirectory } from '../../../test/fixtures';
import { IntelligentWorkspaceView } from './IntelligentWorkspaceView';
import { setWidgetLibrarySlot } from './librarySlot';
import { clearWidgetHtmlCache } from './useWorkspace';
import { pendingRuns } from './widgetRuns';

/** Workspace Intelligent UI đọc từ server (Spec 068): thẻ cá nhân + thẻ của tổ chức, prompt khớp thẻ của tổ chức (Q7). */

const WORKSPACE: WorkspaceView = {
  layout: { items: [{ ref: 'user:wg_1', size: 'm' }, { ref: 'platform:overview', size: 'm' }], version: 4 },
  widgets: [{
    ref: 'user:wg_1', widget_id: 'wg_1', title: 'Đơn trễ tuần này', version: 2, revision: '2', html_sha256: 'b'.repeat(64),
    size_bytes: 20, archived: false, created_at: '2026-10-13T01:00:00Z', updated_at: '2026-10-13T02:00:00Z',
    source: { kind: 'widget_render', file_id: 'cf_2', conversation_id: 'conv_1', run_id: 'run_1', agent_id: 'sample-orchestrator',
      prompt: 'Đơn trễ tuần này' },
  }],
  template_widgets: [{
    ref: 'template:quy-trinh-xu-ly-don', widget_key: 'quy-trinh-xu-ly-don', title: 'Quy trình xử lý đơn', description: 'Thẻ mẫu',
    default_size: 's', default_in_workspace: false, revision: 'c'.repeat(64), html_sha256: 'c'.repeat(64), size_bytes: 10,
  }],
  states: { 'user:wg_1': { state: { done: [true] }, version: 3, widget_version: '2' } },
};

function setup() {
  const slot = document.createElement('div');
  document.body.appendChild(slot);
  setWidgetLibrarySlot(slot);
  const stub = stubFetch((url, init) => {
    if (url.endsWith('/me/workspace')) return jsonResponse(WORKSPACE);
    if (url.includes('/me/workspace/widgets/user%3Awg_1/content')) return new Response('<p class="k-note">12 đơn trễ</p>');
    if (url.endsWith('/me/workspace/layout') && init?.method === 'PUT') {
      const body = JSON.parse(String(init.body));
      return jsonResponse({ items: body.items, version: body.expected_version + 1 });
    }
    if (url.endsWith('/conversations') && init?.method === 'POST') {
      return jsonResponse({ conversation_id: 'conv_new', target_agent_id: 'sample-orchestrator' }, 201);
    }
    if (url.includes('/conversations/conv_new/messages') && init?.method === 'POST') {
      return jsonResponse({ request_id: 'req_1', request_ids: ['req_1'], message_id: 'msg_1', conversation_id: 'conv_new',
        status: 'queued', correlation_id: 'c' }, 202);
    }
    if (url.includes('/conversations/conv_new/messages')) return jsonResponse({ items: [], next_cursor: null });
    return undefined;
  });
  render(
    <WithDirectory>
      <IntelligentWorkspaceView devUser={MANAGER} userName="An" tasks={[]} tasksLoading={false} tasksError={null}
        onReloadTasks={() => {}} notifications={[]} notificationsLoading={false} notificationsError={null}
        onReloadNotifications={() => {}} onOpenNotificationTarget={() => {}} onMarkNotificationRead={() => {}}
        conversations={[]} onOpenConversation={() => {}} onSelectTask={() => {}} onViewAllTasks={() => {}}
        targetAgentId="sample-orchestrator" onChangeTargetAgent={() => {}} onAssignWork={() => {}} sending={false}
        selectedAgentId={null} onSelectAgent={() => {}} libraryOpen onToggleLibrary={() => {}} />
    </WithDirectory>,
  );
  return { stub, library: within(slot) };
}

beforeAll(() => {
  // JSDOM không triển khai cuộn của phần tử (workspace cuộn lên đầu khi thêm thẻ).
  Element.prototype.scrollTo = vi.fn() as unknown as Element['scrollTo'];
});

beforeEach(() => {
  // Giảm chuyển động: JSDOM không có Web Animations API (FLIP của pool bỏ qua khi người dùng chọn giảm chuyển động).
  const original = window.matchMedia;
  vi.stubGlobal('matchMedia', (query: string) => (query.includes('prefers-reduced-motion')
    ? { matches: true, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }
    : original?.(query) ?? { matches: false, media: query, addEventListener() {}, removeEventListener() {},
      addListener() {}, removeListener() {} }));
});

afterEach(() => {
  setWidgetLibrarySlot(null);
  clearWidgetHtmlCache();
  act(() => pendingRuns.clear());
});

describe('IntelligentWorkspaceView', () => {
  it('hiện thẻ đã lưu ở server với HTML theo version và state của người xem; không dùng localStorage', async () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem');
    const { library } = setup();
    const card = await screen.findByRole('region', { name: 'Đơn trễ tuần này' });
    await waitFor(() => expect(card.querySelector('iframe')?.getAttribute('srcdoc')).toContain('12 đơn trễ'));
    expect(card.querySelector('iframe')?.getAttribute('srcdoc')).toContain('"done":[true]');
    expect(within(card).getByText('Bản 2')).toBeInTheDocument();
    expect(library.getByText('Thẻ của tổ chức')).toBeInTheDocument();
    expect(library.getByText('Quy trình xử lý đơn')).toBeInTheDocument();
    expect(setItem).not.toHaveBeenCalledWith(expect.stringContaining('intelligentWorkspace'), expect.anything());
  });

  it('prompt nhắc đúng tên thẻ của tổ chức: thêm thẻ đó vào bố cục, không gọi agent', async () => {
    const { stub, library } = setup();
    await screen.findByRole('region', { name: 'Đơn trễ tuần này' });
    fireEvent.change(library.getByLabelText(/Tạo widget bằng prompt/), { target: { value: 'Cho tôi quy trình xử lý đơn' } });
    fireEvent.click(library.getByRole('button', { name: 'Tạo' }));
    await waitFor(() => expect(stub.callsTo('/me/workspace/layout')).toHaveLength(1));
    expect(stub.callsTo('/me/workspace/layout')[0].body).toEqual({
      items: [{ ref: 'template:quy-trinh-xu-ly-don', size: 's' }, ...WORKSPACE.layout.items], expected_version: 4,
    });
    expect(library.getByRole('status')).toHaveTextContent('Quy trình xử lý đơn');
    expect(stub.callsTo('/conversations')).toHaveLength(0);
  });

  it('prompt khác: agent thật dựng thẻ trong hội thoại riêng, workspace hiện việc đang dựng', async () => {
    const { stub, library } = setup();
    await screen.findByRole('region', { name: 'Đơn trễ tuần này' });
    fireEvent.change(library.getByLabelText(/Tạo widget bằng prompt/), { target: { value: 'Tồn kho theo kho' } });
    fireEvent.click(library.getByRole('button', { name: 'Tạo' }));
    await waitFor(() => expect(stub.callsTo('/conversations/conv_new/messages').length).toBeGreaterThan(0));
    expect(stub.callsTo('/conversations')[0].body).toEqual({ target_agent_id: 'sample-orchestrator' });
    expect(String((stub.callsTo('/conversations/conv_new/messages')[0].body as { text: string }).text))
      .toContain('widget_render');
    expect(await screen.findByRole('region', { name: 'Tồn kho theo kho' })).toBeInTheDocument();
  });
});
