import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeAll, beforeEach, describe, expect, it } from 'vitest';
import App from './App';
import { preloadAllPages } from './lazyPages';
import { SESSION_STORAGE_KEY } from './auth/session';
import { jsonResponse, stubFetch } from './test/apiStub';
import { MANAGER, member } from './test/fixtures';

/**
 * Điều hướng hội thoại ở mức App (React Router 7: điều hướng chạy trong transition, state commit trước
 * URL). Dữ liệu tổng hợp theo Template `_sample`; fetch được stub, không gọi API thật.
 */
const ROOT = 'sample-orchestrator';
const AGENTS = [
  // Thứ tự theo agent_id như GET /agents: agent đầu tiên KHÔNG phải đỉnh tuyến báo cáo.
  { agent_id: 'policy-reader', name: 'Doc quy dinh mau', description: '', role: 'r', applied_revision: 1, disabled: false },
  { agent_id: ROOT, name: 'Dieu phoi mau', description: '', role: 'r', applied_revision: 1, disabled: false },
];
const MEMBERS = [
  member({ member_id: MANAGER, display_name: 'Nguoi mau' }),
  member({ member_id: 'policy-reader', kind: 'agent', display_name: 'Doc quy dinh mau', reports_to: ROOT }),
  member({ member_id: ROOT, kind: 'agent', display_name: 'Dieu phoi mau', reports_to: null }),
];
const CONVERSATION = { conversation_id: 'conv-a', target_agent_id: ROOT, created_at: '2026-09-25T00:00:00Z', version: 1 };
const MESSAGE = {
  message_id: 'msg-a', conversation_id: 'conv-a', author_ref: MANAGER, text: 'Tin nhan cu cua hoi thoai A',
  created_at: '2026-09-25T00:00:00Z', sequence: 1, source_refs: [], request_id: null, run_id: null,
};

const ROOM = {
  room_id: 'phong-mau', name: 'Phong mau', lead_agent_id: ROOT, agent_ids: [ROOT], role_ids: [], conversation_id: 'conv-a',
  members: [{ principal_id: MANAGER, display_name: 'Nguoi mau', position: 'Quan ly', color_index: 0 }],
};

const ASSISTANT = { agent_id: 'admin-assistant', name: 'Tro ly quan tri', description: '', role: 'r', applied_revision: 1, disabled: false,
  can_execute: true, administers_template: true };

function stubApi(options: { membersDelayMs?: number; me?: Record<string, unknown>; rooms?: unknown[]; admin?: boolean; assistant?: boolean;
  conversations?: unknown[] } = {}) {
  return stubFetch((url, init) => {
    const path = url.replace(/^.*\/api\/v1/, '').split('?')[0];
    // Spec 057: không có cookie phiên → 401 (luồng người mẫu như cũ).
    if (path === '/auth/me') {
      return options.me ? jsonResponse(options.me) : jsonResponse({ code: 'unauthenticated', message: 'no session' }, 401);
    }
    if (path === '/auth/logout' && init?.method === 'POST') return new Response(null, { status: 204 });
    if (path === '/conversations' && init?.method === 'POST') {
      return jsonResponse({ ...CONVERSATION, conversation_id: 'conv-new' }, 201);
    }
    if (path === '/conversations') return jsonResponse({ items: options.conversations ?? [CONVERSATION], next_cursor: null });
    if (path === '/conversations/conv-a/messages') return jsonResponse({ items: [MESSAGE], next_cursor: null });
    if (path.endsWith('/requests')) return jsonResponse({ items: [], next_cursor: null });
    if (path.endsWith('/messages') && init?.method === 'POST') {
      return jsonResponse({ request_id: 'req-new', message_id: 'msg-new', correlation_id: 'c' }, 202);
    }
    if (path.endsWith('/messages')) return jsonResponse({ items: [], next_cursor: null });
    if (path === '/agents') return jsonResponse({ items: options.assistant ? [...AGENTS, ASSISTANT] : AGENTS, next_cursor: null });
    if (path === '/members') return jsonResponse({ items: MEMBERS, next_cursor: null });
    if (path === '/tasks' || path === '/notifications') return jsonResponse({ items: [], next_cursor: null });
    if (path === '/rooms') return jsonResponse({ items: options.rooms ?? [], next_cursor: null });  // Spec 055: mặc định không có phòng
    if (path === '/me/preferences' && init?.method !== 'PUT') {
      return jsonResponse({ approval_mode: 'auto', effective_approval_mode: 'auto', org_auto_mode_disabled: false, version: 0,
        updated_at: null });
    }
    if (path === '/connectors/my') return jsonResponse({ template_version: 1, subject: MANAGER, expected_email: null, items: [] });
    if (path === '/admin/overview') {
      return options.admin ? jsonResponse({ org_id: 'org-sample', window_start: '2026-09-25T00:00:00Z', generated_at: '2026-09-25T00:00:00Z',
        runs_running: 0, runs_waiting: 0, runs_failed: 0, approvals_pending: 0, approvals_expired: 0, dead_letters: 0,
        tool_call_errors: 0, tracing_enabled: false, trace_links_enabled: false })
        : jsonResponse({ code: 'forbidden', message: 'viewer_denied' }, 403);
    }
    return undefined;
  });
}

// Các màn là chunk tải muộn (Spec 140 D16): nạp sẵn một lần để test đầu tiên không hết giờ lúc chờ biên dịch module.
beforeAll(async () => {
  await preloadAllPages();
}, 60_000);

beforeEach(() => {
  window.sessionStorage.setItem(SESSION_STORAGE_KEY, MANAGER);
});

afterEach(() => {
  window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
});

async function openConversationA() {
  window.history.pushState({}, '', '/conversations/conv-a');
  render(<App />);
  await screen.findByText('Tin nhan cu cua hoi thoai A', undefined, { timeout: 5000 });
}

/** Chờ thêm vài vòng fetch/render: URL không được bị kéo về hội thoại cũ. */
async function settle() {
  await new Promise((resolve) => setTimeout(resolve, 300));
}

/** Gửi tin đầu tiên ở hội thoại mới; trả về `target_agent_id` của hội thoại được tạo. */
async function sendFirstMessage(stub: ReturnType<typeof stubApi>) {
  fireEvent.change(screen.getByRole('combobox'), { target: { value: 'Xin chao' } });
  fireEvent.submit(screen.getByRole('combobox').closest('form')!);
  // Chỉ POST tạo hội thoại (không tính POST /conversations/{id}/read khi hội thoại đang mở được đánh dấu đã đọc).
  const created = () => stub.callsTo('/conversations').find((call) => call.method === 'POST' && /\/conversations$/.test(call.url));
  await waitFor(() => expect(created()).toBeDefined());
  return (created()?.body as { target_agent_id?: string })?.target_agent_id;
}

describe('App — hội thoại mới từ sidebar khi đang mở một hội thoại', () => {
  it('mục "Hội thoại mới" dưới một agent mở hội thoại mới với đúng agent đó', async () => {
    const stub = stubApi();
    await openConversationA();
    const section = screen.getByRole('region', { name: 'Agent & cuộc trò chuyện' });
    fireEvent.click(within(section).getByText('Doc quy dinh mau').closest('button')!);
    const newButtons = within(section).getAllByRole('button', { name: 'Cuộc trò chuyện mới' });
    fireEvent.click(newButtons[newButtons.length - 1]);

    await waitFor(() => expect(window.location.pathname).toBe('/conversations/new'));
    await settle();
    expect(window.location.pathname).toBe('/conversations/new');
    expect(await sendFirstMessage(stub)).toBe('policy-reader');
  }, 15_000);
});

describe('App — giao việc ở Trang chính', () => {
  it('hội thoại vừa tạo lên URL (F5 mở lại đúng hội thoại), không kẹt ở /conversations/new', async () => {
    const stub = stubApi();
    window.history.pushState({}, '', '/workspace');
    render(<App />);
    const box = await screen.findByRole('textbox', { name: 'Nội dung giao việc' });
    fireEvent.change(box, { target: { value: 'Ra soat ton kho A' } });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Giao việc' })).toBeEnabled());
    fireEvent.submit(box.closest('form')!);
    await waitFor(() => expect(stub.callsTo('/conversations').some((call) => call.method === 'POST')).toBe(true));
    await waitFor(() => expect(window.location.pathname).toBe('/conversations/conv-new'));
  });
});

describe('App — hội thoại mở sẵn cho routine chưa chạy (Spec 140 §1)', () => {
  it('không hiện ở thanh bên (không có số hội thoại dưới agent), mở theo id vẫn được như nút "Mở" ở Hoạt động', async () => {
    const stub = stubApi({ conversations: [{ ...CONVERSATION, conversation_id: 'conv-r', awaiting_routine: true }] });
    window.history.pushState({}, '', '/conversations/conv-r');
    render(<App />);
    await waitFor(() => expect(stub.callsTo('/conversations/conv-r/messages').length).toBeGreaterThan(0));
    const row = document.querySelector(`[data-agent-id="${ROOT}"]`);
    expect(row).not.toBeNull();
    expect(row!.querySelector('.agent-count')).toBeNull();
    await settle();
    expect(window.location.pathname).toBe('/conversations/conv-r');
  });

  it('thẻ "Bắt đầu" ở Trang chính không tính là đã giao việc', async () => {
    stubApi({ conversations: [{ ...CONVERSATION, conversation_id: 'conv-r', awaiting_routine: true }] });
    window.history.pushState({}, '', '/workspace');
    render(<App />);
    const card = await screen.findByRole('region', { name: 'Bắt đầu với cAI' });
    expect(within(card).getByText(/^Đã xong 0\//)).toBeInTheDocument();
  });
});

describe('App — mục Phòng ở sidebar', () => {
  it('người dùng thường thấy phòng mình là thành viên', async () => {
    stubApi({ rooms: [ROOM] });
    await openConversationA();
    expect(await screen.findByTestId('sidebar-rooms')).toHaveTextContent('Phong mau');
  });

  it('admin (có admin.view): không có phòng chat; thanh bên Tổng quan, Template, Thư viện, Quản trị; hội thoại ở lại', async () => {
    const stub = stubApi({ rooms: [ROOM], admin: true });
    await openConversationA();
    await waitFor(() => expect(stub.callsTo('/api/v1/me/access').length).toBeGreaterThan(0));
    await settle();
    expect(window.location.pathname).toBe('/conversations/conv-a');
    expect(screen.queryByTestId('sidebar-rooms')).toBeNull();
    const nav = screen.getByRole('navigation', { name: 'Điều hướng chính' });
    expect(within(nav).getAllByRole('button').map((button) => button.textContent?.trim())).toEqual(['Tổng quan', 'Template', 'Thư viện', 'Quản trị']);
    // Một chuông chung ngoài sidebar cho cả desktop và mobile.
    expect(screen.getByRole('button', { name: 'Thông báo' })).toBeInTheDocument();
    expect(within(document.querySelector('aside.sidebar')! as HTMLElement).queryByRole('button', { name: 'Thông báo' })).toBeNull();
  });

  it('admin vào Công việc / Trang chính thì chuyển về Tổng quan (/overview)', async () => {
    const stub = stubApi({ admin: true });
    window.history.pushState({}, '', '/tasks');
    render(<App />);
    await waitFor(() => expect(stub.callsTo('/api/v1/me/access').length).toBeGreaterThan(0));
    await waitFor(() => expect(window.location.pathname).toBe('/overview'));
  });
});

describe('App — nút Hỏi trợ lý trên màn Quản trị', () => {
  it('admin có trợ lý quản trị: màn Quản trị không còn nút "Hỏi <tên>" ở hàng tab (đã bỏ theo yêu cầu 13/10/2026)', async () => {
    const stub = stubApi({ admin: true, assistant: true });
    window.history.pushState({}, '', '/admin');
    render(<App />);
    // Chunk Quản trị tải muộn (lazy): chờ hàng tab hiện rồi mới kiểm.
    await screen.findByRole('tab', { name: 'Lượt chạy & hàng đợi' }, { timeout: 5000 });
    await waitFor(() => expect(stub.callsTo('/api/v1/me/access').length).toBeGreaterThan(0));
    expect(screen.queryByRole('button', { name: 'Hỏi Tro ly quan tri' })).not.toBeInTheDocument();
  });

  it('không có trợ lý (không agent nào bind template_update): không có nút', async () => {
    const stub = stubApi({ admin: true });
    window.history.pushState({}, '', '/admin');
    render(<App />);
    await waitFor(() => expect(stub.callsTo('/api/v1/me/access').length).toBeGreaterThan(0));
    await settle();
    expect(screen.queryByRole('button', { name: /^Hỏi / })).not.toBeInTheDocument();
  });
});

describe('App — truy cập bàn phím', () => {
  it('có liên kết "Bỏ qua tới nội dung chính" trỏ tới vùng main (đứng đầu thứ tự Tab)', async () => {
    stubApi();
    await openConversationA();
    const skip = screen.getByRole('link', { name: 'Bỏ qua tới nội dung chính' });
    expect(skip).toHaveAttribute('href', '#main');
    expect(document.getElementById('main')).toHaveAttribute('tabindex', '-1');
  });
});

describe('App — thu/hiện sidebar trên desktop', () => {
  afterEach(() => window.localStorage.removeItem('cai.sidebar.collapsed'));

  it('nút ở đầu sidebar thu sidebar, nhớ trong trình duyệt; bấm viên nang mở lại thì hiện', async () => {
    stubApi();
    await openConversationA();
    const sidebar = () => document.querySelector('aside.sidebar')!;
    expect(sidebar()).not.toHaveClass('sidebar-collapsed');
    fireEvent.click(screen.getByRole('button', { name: 'Ẩn thanh bên' }));
    expect(sidebar()).toHaveClass('sidebar-collapsed');
    expect(window.localStorage.getItem('cai.sidebar.collapsed')).toBe('1');
    fireEvent.click(screen.getByRole('button', { name: 'Hiện thanh bên' }));
    expect(sidebar()).not.toHaveClass('sidebar-collapsed');
    expect(window.localStorage.getItem('cai.sidebar.collapsed')).toBe('0');
  });
});

describe('App — route /login', () => {
  async function loginAsSample() {
    fireEvent.click(await screen.findByRole('button', { name: 'Chọn người dùng mẫu' }));
    fireEvent.click(screen.getAllByRole('option').find((option) => option.getAttribute('data-value') === MANAGER)!);
    fireEvent.click(screen.getByRole('button', { name: 'Vào bằng người mẫu' }));
  }

  it('mở trang chọn người mẫu từ đường dẫn /demo/ ngay cả khi link không có fragment', async () => {
    window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
    window.history.replaceState({}, '', '/demo/shared-demo-link');
    let unlocked = false;
    const stub = stubFetch((url, init) => {
      if (url === '/api/preview-access') {
        expect(init?.body).toEqual(new URLSearchParams({ code: 'shared-demo-link' }));
        unlocked = true;
        return new Response(null, { status: 204 });
      }
      if (url === '/api/v1/auth/config') {
        return jsonResponse({ google_enabled: false, dev_identity_enabled: true, preview_access_required: !unlocked });
      }
      if (url === '/api/v1/auth/dev-personas' && unlocked) return jsonResponse({ items: [] });
      return undefined;
    });
    render(<App />);

    expect(await screen.findByRole('button', { name: 'Chọn người dùng mẫu' })).toBeInTheDocument();
    expect(window.location.pathname).toBe('/demo/shared-demo-link');
    expect(window.location.hash).toBe('');
    expect(stub.callsTo('/api/preview-access')).toHaveLength(1);
  });

  it('chưa đăng nhập: chuyển sang /login giữ trang đang mở trong next, đăng nhập xong quay lại', async () => {
    window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
    stubApi();
    window.history.pushState({}, '', '/tasks?tab=mine');
    render(<App />);

    await waitFor(() => expect(window.location.pathname).toBe('/login'));
    expect(new URLSearchParams(window.location.search).get('next')).toBe('/tasks?tab=mine');
    await loginAsSample();
    await waitFor(() => expect(`${window.location.pathname}${window.location.search}`).toBe('/tasks?tab=mine'));
  });

  it('mở / khi chưa đăng nhập thì về /login không kèm next', async () => {
    window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
    stubApi();
    render(<App />);
    await waitFor(() => expect(window.location.pathname).toBe('/login'));
    expect(window.location.search).toBe('');
  });

  it('đã đăng nhập mà vào /login thì đi tiếp tới next nội bộ; next ra ngoài bị bỏ', async () => {
    stubApi();
    // `/agents` cũ (trang Agent đã gộp vào Thành viên) đi tiếp rồi chuyển hướng sang `/members`.
    window.history.pushState({}, '', '/login?next=%2Fagents');
    const { unmount } = render(<App />);
    await waitFor(() => expect(window.location.pathname).toBe('/members'));
    unmount();

    window.history.pushState({}, '', '/login?next=%2F%2Fevil.example');
    render(<App />);
    await waitFor(() => expect(window.location.pathname).toBe('/workspace'));
  });

  it('đã đăng nhập mà mở / thì chuyển sang trang chủ /workspace', async () => {
    stubApi();
    window.history.pushState({}, '', '/');
    render(<App />);
    await waitFor(() => expect(window.location.pathname).toBe('/workspace'));
  });

  it('mở /workspace khi chưa đăng nhập thì về /login không kèm next', async () => {
    window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
    stubApi();
    window.history.pushState({}, '', '/workspace');
    render(<App />);
    await waitFor(() => expect(window.location.pathname).toBe('/login'));
    expect(window.location.search).toBe('');
  });

  it('đăng xuất về /login trơn, không giữ trang cũ làm next', async () => {
    stubApi();
    window.history.pushState({}, '', '/tasks');
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: /^Tài khoản:/ }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Đăng xuất' }));
    await waitFor(() => expect(window.location.pathname).toBe('/login'));
    expect(window.location.search).toBe('');
    expect(window.sessionStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
  });
});

describe('App — giao việc từ Workspace', () => {
  it('composer Workspace hiện agent nhận việc (đỉnh tuyến báo cáo) và gửi đúng agent đó', async () => {
    const stub = stubApi();
    render(<App />);
    const picker = await screen.findByRole('button', { name: /^Agent\ nhận\ việc(: |$)/ });
    await waitFor(() => expect(picker).toHaveTextContent('Dieu phoi mau'));

    fireEvent.change(screen.getByPlaceholderText('Mô tả công việc cần giao'), { target: { value: 'Ra soat kho A' } });
    fireEvent.click(screen.getByRole('button', { name: 'Giao việc' }));

    await waitFor(() => expect(stub.callsTo('/conversations').some((call) => call.method === 'POST')).toBe(true));
    const created = stub.callsTo('/conversations').find((call) => call.method === 'POST');
    expect(created?.body).toMatchObject({ target_agent_id: ROOT });
    await waitFor(() => expect(window.location.pathname).toBe('/conversations/conv-new'));
  });
});

describe('App — danh tính theo phiên Google hoặc người mẫu (Spec 057 §7)', () => {
  const GOOGLE_ME = {
    principal_id: 'user-real-1', org_id: 'org-sample', display_name: 'Nguoi dung Google', auth_method: 'google',
  };

  it('phiên Google: dùng principal của /auth/me, không gửi X-Dev-User, không có banner người mẫu', async () => {
    window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
    const stub = stubApi({ me: GOOGLE_ME });
    window.history.pushState({}, '', '/tasks');
    render(<App />);
    expect(await screen.findByText('Nguoi dung Google')).toBeInTheDocument();
    await waitFor(() => expect(stub.callsTo('/api/v1/members').length).toBeGreaterThan(0));
    expect(window.location.pathname).toBe('/tasks');
    const identified = stub.calls.filter((call) => !call.url.includes('/auth/'));
    expect(identified.length).toBeGreaterThan(0);
    expect(identified.filter((call) => 'X-Dev-User' in call.headers)).toEqual([]);
  });

  it('Spec 174: đăng nhập không nối sang kết nối Calendar nên web không đọc tham số `calendar`', async () => {
    window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
    const stub = stubApi({ me: { ...GOOGLE_ME, google_email: 'nguoi-dung@example.test' } });
    window.history.pushState({}, '', '/tasks?calendar=error&connector=google-personal&reason=account_mismatch');
    render(<App />);
    await waitFor(() => expect(stub.callsTo('/api/v1/members').length).toBeGreaterThan(0));
    expect(screen.queryByText(/tài khoản Google khác với tài khoản đăng nhập/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Google Calendar/)).not.toBeInTheDocument();
  });

  it('phiên Google: Đăng xuất gọi POST /auth/logout rồi về /login', async () => {
    window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
    const stub = stubApi({ me: GOOGLE_ME });
    window.history.pushState({}, '', '/tasks');
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: /^Tài khoản:/ }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Đăng xuất' }));
    await waitFor(() => expect(window.location.pathname).toBe('/login'));
    expect(stub.callsTo('/api/v1/auth/logout').map((call) => call.method)).toEqual(['POST']);
    expect(window.location.search).toBe('');
  });

  it('người mẫu (không có phiên Google): gửi X-Dev-User và không hiện dải "Đang dùng tài khoản mẫu"', async () => {
    const stub = stubApi();
    window.history.pushState({}, '', '/tasks');
    render(<App />);
    await waitFor(() => expect(stub.callsTo('/api/v1/members').length).toBeGreaterThan(0));
    expect(stub.callsTo('/api/v1/members')[0].headers['X-Dev-User']).toBe(MANAGER);
    expect(screen.queryByText(/Đang dùng tài khoản mẫu/)).not.toBeInTheDocument();
    // /auth/me hỏi bằng cookie, không kèm người mẫu.
    expect(stub.callsTo('/api/v1/auth/me')[0].headers['X-Dev-User']).toBeUndefined();
    // Đăng xuất người mẫu không gọi /auth/logout.
    fireEvent.click(screen.getByRole('button', { name: /^Tài khoản:/ }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Đăng xuất' }));
    await waitFor(() => expect(window.location.pathname).toBe('/login'));
    expect(stub.callsTo('/api/v1/auth/logout')).toEqual([]);
  });
});
