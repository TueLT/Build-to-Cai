import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import React from 'react';
import type { GridLayoutProps, Layout, LayoutItem } from 'react-grid-layout';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import type { WorkspaceLayoutItem, WorkspaceView } from '../../../api/client';
import { jsonResponse, stubFetch } from '../../../test/apiStub';
import { MANAGER, WithDirectory } from '../../../test/fixtures';
import { IntelligentWorkspaceView } from './IntelligentWorkspaceView';
import { setWidgetLibrarySlot } from './librarySlot';
import { dataStamp } from './useArtifactData';
import { clearArtifactHtmlCache } from './useWorkspace';
import { pendingRuns } from './artifactRuns';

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
  artifacts: [{
    ref: 'user:wg_1', artifact_id: 'wg_1', title: 'Đơn trễ tuần này', version: 2, revision: '2', html_sha256: 'b'.repeat(64),
    size_bytes: 20, archived: false, created_at: '2026-10-13T01:00:00Z', updated_at: '2026-10-13T02:00:00Z',
    source: { kind: 'artifact_render', file_id: 'cf_2', conversation_id: 'conv_1', run_id: 'run_1', agent_id: 'sample-orchestrator',
      prompt: 'Đơn trễ tuần này' },
  }],
  template_artifacts: [{
    ref: 'template:quy-trinh-xu-ly-don', artifact_key: 'quy-trinh-xu-ly-don', title: 'Quy trình xử lý đơn', description: 'Thẻ mẫu',
    default_size: 's', default_in_workspace: false, revision: 'c'.repeat(64), html_sha256: 'c'.repeat(64), size_bytes: 10,
  }],
  states: { 'user:wg_1': { state: { done: [true] }, version: 3, artifact_version: '2' } },
};

function setup(options: {
  workspace?: WorkspaceView; extra?: (url: string, init?: RequestInit) => Response | undefined; onOpenConversation?: (id: string) => void;
} = {}) {
  const slot = document.createElement('div');
  // Thư viện ở panel phải: x 900–1220 (thả widget của lưới ở đây = ẩn).
  slot.getBoundingClientRect = () => ({ left: 900, right: 1220, top: 0, bottom: 800, width: 320, height: 800, x: 900, y: 0,
    toJSON: () => ({}) });
  document.body.appendChild(slot);
  setWidgetLibrarySlot(slot);
  const stub = stubFetch((url, init) => {
    const extra = options.extra?.(url, init);
    if (extra) return extra;
    if (url.endsWith('/me/workspace')) return jsonResponse(options.workspace ?? WORKSPACE);
    if (url.includes('/me/artifacts/user%3Awg_1/content')) return new Response('<p class="k-note">12 đơn trễ</p>');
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
        conversations={[]} onOpenConversation={options.onOpenConversation ?? (() => {})} onSelectTask={() => {}} onViewAllTasks={() => {}}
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
  clearArtifactHtmlCache();
  act(() => pendingRuns.clear());
});

describe('IntelligentWorkspaceView', () => {
  it('hiện thẻ đã lưu ở server với HTML theo version và state của người xem; không dùng localStorage', async () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem');
    const { library } = setup();
    const card = await screen.findByRole('region', { name: 'Đơn trễ tuần này' });
    await waitFor(() => expect(card.querySelector('iframe')?.getAttribute('srcdoc')).toContain('12 đơn trễ'));
    expect(card.querySelector('iframe')?.getAttribute('srcdoc')).toContain('"done":[true]');
    expect(library.getByText('Artifact của tổ chức')).toBeInTheDocument();
    expect(library.getByText('Quy trình xử lý đơn')).toBeInTheDocument();
    expect(setItem).not.toHaveBeenCalledWith(expect.stringContaining('intelligentWorkspace'), expect.anything());
  });

  it('prompt nhắc đúng tên thẻ của tổ chức: thêm thẻ đó vào bố cục, không gọi agent', async () => {
    const { stub, library } = setup();
    await screen.findByRole('region', { name: 'Đơn trễ tuần này' });
    fireEvent.change(library.getByLabelText(/Tạo artifact bằng prompt/), { target: { value: 'Cho tôi quy trình xử lý đơn' } });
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
    fireEvent.change(library.getByLabelText(/Tạo artifact bằng prompt/), { target: { value: 'Tồn kho theo kho' } });
    fireEvent.click(library.getByRole('button', { name: 'Tạo' }));
    await waitFor(() => expect(stub.callsTo('/conversations/conv_new/messages').length).toBeGreaterThan(0));
    expect(stub.callsTo('/conversations')[0].body).toEqual({ target_agent_id: 'sample-orchestrator' });
    expect(String((stub.callsTo('/conversations/conv_new/messages')[0].body as { text: string }).text))
      .toContain('artifact_render');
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

  it('cỡ nhanh trong menu ⋯ (đường bàn phím): đặt ô theo bảng cỡ', async () => {
    const { stub } = setup();
    const card = await screen.findByRole('region', { name: 'Đơn trễ tuần này' });
    fireEvent.click(within(card).getByRole('button', { name: 'Thao tác' }));
    expect(within(screen.getByRole('menu')).getByRole('button', { name: 'Cỡ vừa' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(within(screen.getByRole('menu')).getByRole('button', { name: 'Cỡ lớn' }));
    expect(screen.queryByRole('menu')).toBeNull();                 // chọn xong thì menu đóng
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


describe('IntelligentWorkspaceView — số liệu làm mới được (Spec 068 §7)', () => {
  const AS_OF = '2026-10-14T01:00:00Z';
  const FRESH_AS_OF = '2026-10-14T02:30:00Z';
  const DATA = { so_xe_san_sang: 291 };
  const REFRESHABLE: WorkspaceView = {
    ...WORKSPACE,
    layout: { items: [cell('user:wg_1', 0, 0, 6, 6), cell('template:quy-trinh-xu-ly-don', 6, 0, 6, 6)], version: 4 },
    artifacts: [{ ...WORKSPACE.artifacts[0], refreshable: true }],
    template_artifacts: [{ ...WORKSPACE.template_artifacts[0], refreshable: true }],
  };
  const USER_DATA = '/me/artifacts/user%3Awg_1/data';
  const ORG_DATA = '/me/artifacts/template%3Aquy-trinh-xu-ly-don/data';
  const stampText = (iso: string) => {
    const stamp = dataStamp(iso)!;
    return `${stamp.time} ${stamp.date}`;           // mốc ngắn ở góc phải header (Spec 068 §8.3)
  };

  /** Server giả: thẻ cá nhân đã có số đầu ở header; thẻ Template chưa có snapshot (tự làm mới một lần). */
  function dataServer(refresh: (url: string) => Response) {
    return (url: string, init?: RequestInit) => {
      if (url.includes('/refresh') && init?.method === 'POST') return refresh(url);
      if (url.includes(USER_DATA)) return jsonResponse({ data: { readiness: DATA }, data_as_of: AS_OF, errors: [] });
      if (url.includes(ORG_DATA)) return jsonResponse({ data: null, data_as_of: null, errors: [] });
      if (url.includes('/me/artifacts/template%3Aquy-trinh-xu-ly-don/content')) return new Response('<p>quy trình</p>');
      return undefined;
    };
  }
  const refreshView = (data: object, errors: object[] = [], asOf = FRESH_AS_OF) =>
    jsonResponse({ data, data_as_of: asOf, errors });

  it('thẻ có nguồn: nút Làm mới + "Số liệu lúc …", thẻ nhận số đầu; làm mới gọi POST một lần, không dựng lại khung', async () => {
    const { stub } = setup({ workspace: REFRESHABLE, extra: dataServer(() => refreshView({ readiness: { so_xe_san_sang: 300 } })) });
    const card = await screen.findByRole('region', { name: 'Đơn trễ tuần này' });
    await waitFor(() => expect(within(card).getByTestId('data-as-of')).toHaveTextContent(stampText(AS_OF)));
    // Khung thẻ mount sau khi Trang chính sẵn sàng (Spec 140 D16): chờ iframe, máy tải nặng có lúc chưa có ngay.
    const frame = await waitFor(() => {
      const element = card.querySelector('iframe');
      expect(element).not.toBeNull();
      return element!;
    });
    await waitFor(() => expect(frame.getAttribute('srcdoc')).toContain('"so_xe_san_sang":291'));
    const before = frame.getAttribute('srcdoc')!;
    fireEvent.click(within(card).getByRole('button', { name: 'Làm mới số liệu' }));
    await waitFor(() => expect(within(card).getByTestId('data-as-of')).toHaveTextContent(stampText(FRESH_AS_OF)));
    // Một POST cho thẻ cá nhân (bấm nút); thẻ Template trong bố cục tự làm mới riêng một lần.
    const own = stub.callsTo('/refresh').filter((call) => call.url.includes('user%3Awg_1'));
    expect(own.map((call) => call.url)).toEqual([expect.stringContaining('/me/artifacts/user%3Awg_1/refresh')]);
    expect(card.querySelector('iframe')!.getAttribute('srcdoc')).toBe(before);  // số mới vào thẻ bằng cai-card:data
    expect(card.querySelector('iframe')).toBe(frame);
    expect(within(card).queryByTestId('data-errors')).toBeNull();
    // Mặt thẻ không còn chân thẻ: không "ảnh chụp lúc dựng thẻ", không "sắp có", không Version.
    expect(within(card).queryByText('Số liệu chụp lúc dựng thẻ')).toBeNull();
    expect(within(card).queryByText(/sắp có/i)).toBeNull();
  });

  it('thẻ Template có nguồn mà người xem chưa có snapshot: tự làm mới một lần khi thẻ hiện', async () => {
    const { stub } = setup({ workspace: REFRESHABLE,
      extra: dataServer(() => refreshView({ readiness: { so_xe_san_sang: 12 } })) });
    const org = await screen.findByRole('region', { name: 'Quy trình xử lý đơn' });
    await waitFor(() => expect(within(org).getByTestId('data-as-of')).toHaveTextContent(stampText(FRESH_AS_OF)));
    const auto = stub.callsTo('/refresh').filter((call) => call.url.includes('template%3Aquy-trinh-xu-ly-don'));
    expect(auto).toHaveLength(1);
    await waitFor(() => expect(org.querySelector('iframe')?.getAttribute('srcdoc')).toContain('"so_xe_san_sang":12'));
    expect(stub.callsTo('/refresh').filter((call) => call.url.includes('user%3Awg_1'))).toHaveLength(0);  // thẻ cá nhân không tự làm mới
  });

  it('nguồn lỗi: dấu cảnh báo liệt kê từng nguồn theo mã lỗi; số của nguồn khác vẫn cập nhật', async () => {
    setup({ workspace: REFRESHABLE, extra: dataServer(() => refreshView(
      { readiness: { so_xe_san_sang: 300 } }, [{ key: 'ticket', code: 'denied', message: 'x' },
        { key: 'gia', code: 'not_json', message: 'y' }])) });
    const card = await screen.findByRole('region', { name: 'Đơn trễ tuần này' });
    await waitFor(() => expect(within(card).getByTestId('data-as-of')).toHaveTextContent(stampText(AS_OF)));
    fireEvent.click(within(card).getByRole('button', { name: 'Làm mới số liệu' }));
    const warning = await within(card).findByTestId('data-errors');
    expect(warning).toHaveAttribute('aria-label', expect.stringContaining('ticket: bạn không có quyền đọc nguồn này'));
    expect(warning).toHaveAttribute('aria-label', expect.stringContaining('gia: kết quả của tool không phải JSON'));
    expect(warning.getAttribute('title')).toContain('ticket: bạn không có quyền đọc nguồn này');
    expect(within(card).getByTestId('data-as-of')).toHaveTextContent(stampText(FRESH_AS_OF));
  });

  it('429 refresh_too_soon: nút tạm khoá, không gọi lại, không báo lỗi', async () => {
    const { stub } = setup({ workspace: REFRESHABLE, extra: dataServer(() => jsonResponse(
      { code: 'refresh_too_soon', message: 'x', correlation_id: 'c', retryable: true, retry_after: 30 }, 429)) });
    const card = await screen.findByRole('region', { name: 'Đơn trễ tuần này' });
    await waitFor(() => expect(within(card).getByTestId('data-as-of')).toHaveTextContent(stampText(AS_OF)));
    const button = within(card).getByRole('button', { name: 'Làm mới số liệu' });
    fireEvent.click(button);
    await waitFor(() => expect(button).toBeDisabled());
    expect(button).toHaveAttribute('title', 'Vừa làm mới xong, thử lại sau ít giây');
    fireEvent.click(button);
    expect(stub.callsTo('/refresh').filter((call) => call.url.includes('user%3Awg_1'))).toHaveLength(1);
    expect(screen.queryByRole('alert')).toBeNull();
    expect(within(card).getByTestId('data-as-of')).toHaveTextContent(stampText(AS_OF));  // giữ số cũ
  });

  it('thẻ không có nguồn: không có nút Làm mới hay dòng số liệu, không gọi route data', async () => {
    const { stub } = setup();
    const card = await screen.findByRole('region', { name: 'Đơn trễ tuần này' });
    await waitFor(() => expect(card.querySelector('iframe')?.getAttribute('srcdoc')).toContain('12 đơn trễ'));
    expect(within(card).queryByRole('button', { name: 'Làm mới số liệu' })).toBeNull();
    expect(within(card).queryByTestId('data-as-of')).toBeNull();
    expect(within(card).queryByText('Số liệu chụp lúc dựng thẻ')).toBeNull();   // không còn chân thẻ cho thẻ không nguồn
    expect(stub.callsTo('/data')).toHaveLength(0);
  });
});


describe('IntelligentWorkspaceView — mặt thẻ gọn (Spec 068 §8.3)', () => {
  it('mặt thẻ chỉ có tiêu đề và nội dung: không dòng phụ prompt · agent, không chân thẻ, không chữ "sắp có"; thư viện không còn ô "Dữ liệu sống"', async () => {
    const { library } = setup();
    const card = await screen.findByRole('region', { name: 'Đơn trễ tuần này' });
    await waitFor(() => expect(card.querySelector('iframe')?.getAttribute('srcdoc')).toContain('12 đơn trễ'));
    expect(within(card).queryByText(/“Đơn trễ tuần này” ·/)).toBeNull();           // dòng phụ (prompt · agent)
    expect(within(card).queryByText(/Agent dựng:/)).toBeNull();
    for (const footer of [/Số liệu chụp lúc dựng thẻ/, /Bản \d/, /Version \d/, /Nguồn: câu trả lời/, /Tự cập nhật từ tool/, /sắp có/i]) {
      expect(within(card).queryByText(footer)).toBeNull();
    }
    expect(within(card).getByRole('heading', { name: /Đơn trễ tuần này/ })).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: 'Thao tác' })).toBeInTheDocument();
    expect(card.querySelector('footer')).toBeNull();
    // Thư viện: bỏ ô "Dữ liệu sống – Sắp có".
    expect(library.queryByText('Dữ liệu sống')).toBeNull();
    expect(library.queryByText(/Sắp có/)).toBeNull();
    expect(library.queryByRole('checkbox')).toBeNull();
    // Thẻ Template cũng không có chân thẻ "Thẻ của tổ chức, khai trong Template" trên mặt thẻ.
  });

  it('menu ⋯ của thẻ cá nhân: Dựng lại, Mở hội thoại nguồn, cỡ nhanh, Ẩn khỏi workspace và chú thích "Version n · agent"', async () => {
    const opened: string[] = [];
    setup({ onOpenConversation: (id) => opened.push(id) });
    const card = await screen.findByRole('region', { name: 'Đơn trễ tuần này' });
    const button = within(card).getByRole('button', { name: 'Thao tác' });
    expect(button).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(button);
    expect(button).toHaveAttribute('aria-expanded', 'true');
    const menu = screen.getByRole('menu');
    expect(within(menu).getAllByRole('menuitem').map((item) => item.textContent)).toEqual([
      'Dựng lạigiữ bố cục', 'Mở hội thoại nguồn', 'Ẩn khỏi workspace']);
    expect(within(menu).getByRole('group', { name: 'Cỡ widget' })).toBeInTheDocument();
    expect(menu).toHaveTextContent(/Version 2 · /);
    fireEvent.click(within(menu).getByRole('menuitem', { name: /Mở hội thoại nguồn/ }));
    expect(opened).toEqual(['conv_1']);
    expect(screen.queryByRole('menu')).toBeNull();
    fireEvent.click(button);
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('menu')).toBeNull();
  });

  it('Ẩn khỏi workspace ở menu ⋯: bỏ thẻ khỏi bố cục (một PUT)', async () => {
    const { stub } = setup();
    const card = await screen.findByRole('region', { name: 'Đơn trễ tuần này' });
    fireEvent.click(within(card).getByRole('button', { name: 'Thao tác' }));
    fireEvent.click(within(screen.getByRole('menu')).getByRole('menuitem', { name: 'Ẩn khỏi workspace' }));
    await waitFor(() => expect(stub.callsTo('/me/workspace/layout')).toHaveLength(1));
    expect((stub.callsTo('/me/workspace/layout')[0].body as { items: WorkspaceLayoutItem[] }).items.map((item) => item.ref))
      .toEqual(['platform:overview']);
  });

  it('thẻ Template: menu ⋯ chỉ có mục áp dụng được (không Dựng lại, không Mở hội thoại nguồn), chú thích là thẻ của tổ chức', async () => {
    setup({ workspace: { ...WORKSPACE, layout: { items: [cell('template:quy-trinh-xu-ly-don', 0, 0, 6, 6)], version: 4 } },
      extra: (url) => (url.includes('/me/artifacts/template%3Aquy-trinh-xu-ly-don/content') ? new Response('<p>quy trình</p>') : undefined) });
    const card = await screen.findByRole('region', { name: 'Quy trình xử lý đơn' });
    fireEvent.click(within(card).getByRole('button', { name: 'Thao tác' }));
    const menu = screen.getByRole('menu');
    expect(within(menu).getAllByRole('menuitem').map((item) => item.textContent)).toEqual(['Ẩn khỏi workspace']);
    expect(within(menu).getByRole('group', { name: 'Cỡ widget' })).toBeInTheDocument();
    expect(menu).toHaveTextContent('Artifact của tổ chức, khai trong Template');
    expect(card.querySelector('footer')).toBeNull();                                  // không còn chân thẻ
  });

  it('Dựng lại ở menu ⋯ gửi agent câu kèm file_id của version hiện hành và yêu cầu giữ bố cục (§8.4)', async () => {
    const { stub } = setup({ extra: (url, init) => {
      if (url.includes('/conversations/conv_1/messages') && init?.method === 'POST') {
        return jsonResponse({ request_id: 'req_9', request_ids: ['req_9'], message_id: 'msg_9', conversation_id: 'conv_1',
          status: 'queued', correlation_id: 'c' }, 202);
      }
      return url.includes('/conversations/conv_1/messages') ? jsonResponse({ items: [], next_cursor: null }) : undefined;
    } });
    const card = await screen.findByRole('region', { name: 'Đơn trễ tuần này' });
    fireEvent.click(within(card).getByRole('button', { name: 'Thao tác' }));
    fireEvent.click(within(screen.getByRole('menu')).getByRole('menuitem', { name: /Dựng lại/ }));
    await waitFor(() => expect(stub.callsTo('/conversations/conv_1/messages').some((call) => (call.body as { text?: string })?.text)).toBe(true));
    const sent = stub.callsTo('/conversations/conv_1/messages').find((call) => (call.body as { text?: string })?.text)!.body as {
      text: string; mentions: string[]; target_agent_id: string };
    expect(sent.text).toContain('Dựng lại artifact “Đơn trễ tuần này”');
    expect(sent.text).toContain('file_id cf_2');                                      // file thẻ của version hiện hành
    expect(sent.text).toContain('files_read');
    expect(sent.text).toContain('giữ nguyên bố cục');
    expect(sent.text).toContain('artifact_key');                                         // thẻ dựng từ thẻ Template thì dùng lại đúng key
    expect(sent.text).toContain('Yêu cầu ban đầu của artifact: “Đơn trễ tuần này”');
    expect(sent.mentions).toEqual(['agent:sample-orchestrator']);
    // Thẻ hiện "đang dựng lại" trong lúc chờ; menu không còn mục Dựng lại cho thẻ đang dựng.
    await within(card).findByText(/đang lấy dữ liệu/);
    fireEvent.click(within(card).getByRole('button', { name: 'Thao tác' }));
    expect(within(screen.getByRole('menu')).queryByRole('menuitem', { name: /Dựng lại/ })).toBeNull();
  });
});
