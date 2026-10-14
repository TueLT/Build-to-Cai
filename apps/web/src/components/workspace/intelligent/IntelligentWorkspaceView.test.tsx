import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import React from 'react';
import type { GridLayoutProps, Layout, LayoutItem } from 'react-grid-layout';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import type { WorkspaceLayoutItem, WorkspaceView } from '../../../api/client';
import { jsonResponse, stubFetch } from '../../../test/apiStub';
import { MANAGER, WithDirectory } from '../../../test/fixtures';
import { IntelligentWorkspaceView } from './IntelligentWorkspaceView';
import { setWidgetLibrarySlot } from './librarySlot';
import { clearWidgetHtmlCache } from './useWorkspace';
import { pendingRuns } from './widgetRuns';

/**
 * Workspace Intelligent UI đọc từ server (Spec 068): thẻ cá nhân + thẻ của tổ chức, prompt khớp thẻ của tổ chức (Q7), lưới
 * 12 cột (§5). Lưới là react-grid-layout thật; test lấy props đã truyền cho lưới để gọi callback kéo/đổi cỡ/thả như lưới
 * gọi khi người dùng thả chuột (JSDOM không mô phỏng được kéo chuột của react-draggable).
 */

const grid = vi.hoisted(() => ({ props: null as GridLayoutProps | null }));
vi.mock('react-grid-layout', async (importOriginal) => {
  const actual = await importOriginal<typeof import('react-grid-layout')>();
  const Spy = (props: GridLayoutProps) => {
    grid.props = props;
    return React.createElement(actual.default, props);
  };
  return { ...actual, default: Spy };
});

const cell = (ref: string, x: number, y: number, w: number, h: number): WorkspaceLayoutItem => ({ ref, x, y, w, h });
const gridItem = ({ ref, ...rest }: WorkspaceLayoutItem): LayoutItem => ({ i: ref, ...rest });
const mouse = (type: string, clientX = 0, clientY = 0) => new MouseEvent(type, { clientX, clientY });

const WORKSPACE: WorkspaceView = {
  layout: { items: [cell('user:wg_1', 0, 0, 6, 6), cell('platform:overview', 6, 0, 6, 6)], version: 4 },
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
  // Thư viện ở panel phải: x 900–1220 (thả widget của lưới ở đây = ẩn).
  slot.getBoundingClientRect = () => ({ left: 900, right: 1220, top: 0, bottom: 800, width: 320, height: 800, x: 900, y: 0,
    toJSON: () => ({}) });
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

/** `narrow`: màn dưới breakpoint md. Luôn giảm chuyển động: JSDOM không có Web Animations API (ẩn widget không thu nhỏ). */
function stubMedia(narrow = false) {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query.includes('prefers-reduced-motion') || (narrow && query.includes('max-width: 767px')),
    media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {},
  }));
}

beforeEach(() => {
  stubMedia();
  grid.props = null;
  // Khung lưới rộng cố định 1200px (JSDOM không dàn trang): cột = (1200 − 11·16) / 12 ≈ 85,3px.
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(1200);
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
    // Thẻ của tổ chức vào góc trên trái với cỡ khởi đầu `s` (4×6); widget bên dưới dời xuống, widget bên phải dồn lên lại.
    expect(stub.callsTo('/me/workspace/layout')[0].body).toEqual({
      items: [cell('template:quy-trinh-xu-ly-don', 0, 0, 4, 6), cell('platform:overview', 6, 0, 6, 6), cell('user:wg_1', 0, 6, 6, 6)],
      expected_version: 4,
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

describe('lưới 12 cột (Spec 068 §5)', () => {
  const layoutCalls = (stub: ReturnType<typeof setup>['stub']) => stub.callsTo('/me/workspace/layout')
    .map((call) => (call.body as { items: WorkspaceLayoutItem[] }).items);
  const itemOf = (region: HTMLElement) => region.parentElement as HTMLElement;

  it('mỗi widget lấp đúng ô của nó (hàng 40px, cách 16px); thẻ HTML cao bằng ô, cuộn bên trong', async () => {
    setup();
    const card = await screen.findByRole('region', { name: 'Đơn trễ tuần này' });
    const overview = screen.getByRole('region', { name: 'Tổng quan công việc' });
    // 6 cột: 6·85,3 + 5·16 = 592px; 6 hàng: 6·40 + 5·16 = 320px; cột 6 bắt đầu ở 6·(85,3 + 16) = 608px.
    expect(itemOf(card).style.width).toBe('592px');
    expect(itemOf(card).style.height).toBe('320px');
    expect(itemOf(overview).style.transform).toBe('translate(608px,0px)');
    await waitFor(() => expect(card.querySelector('iframe')?.style.height).toBe('100%'));
    expect(card.querySelector('.iw-drag-handle')).not.toBeNull();
    expect(itemOf(card).querySelector('.react-resizable-handle-se')).toHaveAttribute('title', 'Kéo để đổi cỡ (bám theo ô lưới)');
    expect(grid.props?.dragConfig).toMatchObject({ enabled: true, handle: '.iw-drag-handle' });
  });

  it('kéo góc đổi cỡ: lưu một lần khi thả, ô bám lưới, widget vướng dời xuống', async () => {
    const { stub } = setup();
    await screen.findByRole('region', { name: 'Đơn trễ tuần này' });
    const resized: Layout = [{ i: 'user:wg_1', x: 0, y: 0, w: 12, h: 8 }, { i: 'platform:overview', x: 6, y: 8, w: 6, h: 6 }];
    act(() => grid.props!.onResizeStop!(resized, resized[0], resized[0], null, mouse('mouseup'), null));
    await waitFor(() => expect(layoutCalls(stub)).toEqual([[cell('user:wg_1', 0, 0, 12, 8), cell('platform:overview', 6, 8, 6, 6)]]));
  });

  it('kéo widget ở tay nắm rồi thả: lưu ô mới; kéo sang thư viện rồi thả: ẩn widget', async () => {
    const { stub, library } = setup();
    await screen.findByRole('region', { name: 'Đơn trễ tuần này' });
    const layout = WORKSPACE.layout.items.map(gridItem);
    const moved: Layout = [{ ...layout[0], y: 6 }, { ...layout[1], x: 0 }];
    act(() => grid.props!.onDragStart!(layout, layout[1], layout[1], null, mouse('mousedown'), null));
    act(() => grid.props!.onDragStop!(moved, layout[1], moved[1], null, mouse('mouseup', 300, 100), null));
    await waitFor(() => expect(layoutCalls(stub)).toHaveLength(1));
    expect(layoutCalls(stub)[0]).toEqual([cell('platform:overview', 0, 0, 6, 6), cell('user:wg_1', 0, 6, 6, 6)]);

    act(() => grid.props!.onDragStart!(layout, layout[0], layout[0], null, mouse('mousedown'), null));
    act(() => grid.props!.onDrag!(layout, layout[0], layout[0], null, mouse('mousemove', 1000, 300), null));
    expect(library.getByText('Thả vào thư viện để ẩn widget khỏi workspace')).toBeInTheDocument();
    act(() => grid.props!.onDragStop!(layout, layout[0], layout[0], null, mouse('mouseup', 1000, 300), null));
    await waitFor(() => expect(layoutCalls(stub)).toHaveLength(2));
    expect(layoutCalls(stub)[1].map((item) => item.ref)).toEqual(['platform:overview']);
    expect(library.queryByText('Thả vào thư viện để ẩn widget khỏi workspace')).toBeNull();
  });

  it('kéo thẻ từ thư viện vào lưới: ô giữ chỗ đúng cỡ khởi đầu, thả vào đúng ô đó', async () => {
    const { stub, library } = setup();
    await screen.findByRole('region', { name: 'Đơn trễ tuần này' });
    const dataTransfer = { setData: vi.fn(), getData: () => '', effectAllowed: '', dropEffect: '' };
    fireEvent.dragStart(library.getByText('Quy trình xử lý đơn').closest('li')!, { dataTransfer });
    const dropConfig = grid.props!.dropConfig!;
    expect(dropConfig.enabled).toBe(true);
    expect(dropConfig.onDragOver!(new Event('dragover') as DragEvent)).toEqual({ w: 4, h: 6 });
    act(() => grid.props!.onDrop!([], { i: '__dropping-elem__', x: 6, y: 0, w: 4, h: 6 }, new Event('drop')));
    await waitFor(() => expect(layoutCalls(stub)).toEqual([[
      cell('user:wg_1', 0, 0, 6, 6), cell('template:quy-trinh-xu-ly-don', 6, 0, 4, 6), cell('platform:overview', 6, 6, 6, 6),
    ]]));
  });

  it('cỡ nhanh bằng nút (đường bàn phím): đặt ô theo bảng cỡ', async () => {
    const { stub } = setup();
    const card = await screen.findByRole('region', { name: 'Đơn trễ tuần này' });
    expect(within(card).getByRole('button', { name: 'Cỡ vừa' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(within(card).getByRole('button', { name: 'Cỡ lớn' }));
    await waitFor(() => expect(layoutCalls(stub)).toEqual([[cell('user:wg_1', 0, 0, 12, 9), cell('platform:overview', 6, 9, 6, 6)]]));
  });

  it('màn hẹp: một cột theo hàng rồi cột, không kéo/đổi cỡ', async () => {
    stubMedia(true);
    setup();
    const card = await screen.findByRole('region', { name: 'Đơn trễ tuần này' });
    const overview = screen.getByRole('region', { name: 'Tổng quan công việc' });
    expect(itemOf(card).style.width).toBe('1200px');
    expect(itemOf(overview).style.transform).toBe('translate(0px,336px)');
    expect(card.querySelector('.iw-drag-handle')).toBeNull();
    expect(grid.props).toMatchObject({ dragConfig: { enabled: false }, resizeConfig: { enabled: false }, dropConfig: { enabled: false } });
  });
});
