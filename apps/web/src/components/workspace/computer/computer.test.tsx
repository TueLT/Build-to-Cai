import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ApprovalView, ComputerSessionView, ComputerStepView } from '../../../api/client';
import { errorResponse, jsonResponse, stubFetch } from '../../../test/apiStub';
import { MANAGER, WithDirectory } from '../../../test/fixtures';
import { ApprovalPanel } from '../ApprovalPanel';
import { ComputerLiveView } from './ComputerLiveView';
import { ComputerPanel } from './ComputerPanel';
import { ComputerStripLine } from './ComputerStripLine';
import { ComputerFixSteps } from './ComputerFixSteps';
import { SignInForm } from './SignInForm';
import { ComputerPolicySettings } from '../../settings/ComputerPolicySettings';

const SESSION_ID = `cs_${'a'.repeat(32)}`;
const LOGIN_ID = `cl_${'b'.repeat(32)}`;
const ACTION_ID = `ca_${'c'.repeat(32)}`;
const NOW = new Date().toISOString();

function session(overrides: Partial<ComputerSessionView> = {}): ComputerSessionView {
  return {
    session_id: SESSION_ID, agent_id: 'sample-orchestrator', principal_id: MANAGER, kind: 'browser', backend: 'local',
    status: 'ready', controller: 'agent', url: 'https://shop.example/login', title: 'Cửa hàng', viewport: [1280, 800],
    blocked: [], created_at: NOW, last_active_at: NOW, expires_at: NOW, waiting_for_user: false, ...overrides,
  };
}

/** Websocket giả: test mở, gửi tin và đóng thay server. */
class FakeSocket {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSING = 2;
  static readonly CLOSED = 3;
  static instances: FakeSocket[] = [];
  readyState = FakeSocket.CONNECTING;
  binaryType = 'blob';
  sent: Record<string, unknown>[] = [];
  closedWith: number | null = null;
  onmessage: ((event: { data: unknown }) => void) | null = null;
  onclose: ((event: { code: number }) => void) | null = null;
  constructor(readonly url: string) {
    FakeSocket.instances.push(this);
  }
  send(data: string) {
    this.sent.push(JSON.parse(data) as Record<string, unknown>);
  }
  close(code = 1000) {
    this.closedWith = code;
    this.readyState = FakeSocket.CLOSED;
  }
  serverState(state: Record<string, unknown>) {
    this.readyState = FakeSocket.OPEN;
    act(() => this.onmessage?.({ data: JSON.stringify({ type: 'state', ...state }) }));
  }
  serverFrame() {
    this.readyState = FakeSocket.OPEN;
    act(() => this.onmessage?.({ data: new Blob(['jpeg'], { type: 'image/jpeg' }) }));
  }
  serverClose(code: number) {
    this.readyState = FakeSocket.CLOSED;
    act(() => this.onclose?.({ code }));
  }
}

const lastSocket = () => FakeSocket.instances[FakeSocket.instances.length - 1];

beforeEach(() => {
  FakeSocket.instances = [];
  vi.stubGlobal('WebSocket', FakeSocket);
  vi.stubGlobal('createImageBitmap', vi.fn(async () => ({ width: 1280, height: 800, close: vi.fn() })));
});

function computerApi(extra: (url: string, init?: RequestInit) => Response | undefined = () => undefined) {
  let controller: ComputerSessionView['controller'] = 'agent';
  return stubFetch((url, init) => {
    if (url.endsWith('/live-ticket')) {
      return jsonResponse({ ticket: `ticket-${FakeSocket.instances.length}`, expires_in: 60,
        path: `/api/v1/computer/sessions/${SESSION_ID}/live` });
    }
    if (url.endsWith('/control')) {
      const { action } = JSON.parse(String(init?.body)) as { action: 'take' | 'return' };
      controller = action === 'take' ? 'user' : 'agent';
      return jsonResponse(session({ controller }));
    }
    return extra(url, init);
  });
}

describe('ComputerLiveView', () => {
  it('watches without control, takes over, types (text and keys) and returns control', async () => {
    const api = computerApi();
    render(<WithDirectory><ComputerLiveView session={session()} devUser={MANAGER} onSessionChange={vi.fn()} /></WithDirectory>);
    await waitFor(() => expect(FakeSocket.instances).toHaveLength(1));
    const socket = lastSocket();
    expect(socket.url).toBe(`ws://${window.location.host}/api/v1/computer/sessions/${SESSION_ID}/live?ticket=ticket-0`);
    expect(screen.getByTestId('computer-status')).toHaveTextContent('Đang kết nối');

    socket.serverState({ status: 'ready', controller: 'agent', url: 'https://shop.example/login', title: 'Cửa hàng',
      waiting_for_user: false });
    socket.serverFrame();
    expect(screen.getByTestId('computer-status')).toHaveTextContent('Trực tiếp');
    expect(screen.getByTestId('computer-controller')).toHaveTextContent('Điều phối mẫu đang điều khiển');
    expect(screen.getByRole('img', { name: 'Màn hình máy tính của Điều phối mẫu: Cửa hàng' })).toBeInTheDocument();
    // Xem không trao quyền: chưa có ô bàn phím.
    expect(screen.queryByTestId('computer-keyboard')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Tiếp quản' }));
    await screen.findByRole('button', { name: 'Trả quyền' });
    expect(api.callsTo('/control')[0].body).toEqual({ action: 'take' });
    expect(screen.getByTestId('computer-controller')).toHaveTextContent('Bạn đang điều khiển');
    expect(await screen.findByText('Bạn đang điều khiển máy tính.')).toBeInTheDocument();

    const keyboard = screen.getByTestId('computer-keyboard');
    fireEvent.input(keyboard, { data: 'đ', inputType: 'insertText' });
    fireEvent.keyDown(keyboard, { key: 'Backspace', code: 'Backspace' });
    fireEvent.keyDown(keyboard, { key: 'a', code: 'KeyA', ctrlKey: true });
    expect(socket.sent).toEqual([
      { type: 'text', text: 'đ' },
      { type: 'key', action: 'down', key: 'Backspace', code: 'Backspace', ctrl: false, alt: false, shift: false, meta: false },
      { type: 'key', action: 'down', key: 'a', code: 'KeyA', ctrl: true, alt: false, shift: false, meta: false },
    ]);

    // Esc hai lần: bàn phím rời máy (Esc đầu vẫn đi vào máy như mọi phím).
    keyboard.focus();
    fireEvent.keyDown(keyboard, { key: 'Escape', code: 'Escape' });
    fireEvent.keyDown(keyboard, { key: 'Escape', code: 'Escape' });
    expect(document.activeElement).not.toBe(keyboard);
    expect(socket.sent.filter((message) => message.key === 'Escape')).toHaveLength(1);
    expect(screen.getByText('Bàn phím đã rời máy tính của agent.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Trả quyền' }));
    await screen.findByRole('button', { name: 'Tiếp quản' });
    expect(api.callsTo('/control')[1].body).toEqual({ action: 'return' });
  });

  it('shows reconnecting on a dropped screen, reconnects with a new ticket and stops when the session ends', async () => {
    const api = computerApi();
    render(<WithDirectory><ComputerLiveView session={session()} devUser={MANAGER} onSessionChange={vi.fn()} /></WithDirectory>);
    await waitFor(() => expect(FakeSocket.instances).toHaveLength(1));
    lastSocket().serverState({ status: 'ready', controller: 'agent' });
    lastSocket().serverClose(1011);
    expect(screen.getByTestId('computer-status')).toHaveTextContent('Đang nối lại');
    await waitFor(() => expect(FakeSocket.instances).toHaveLength(2));
    expect(api.callsTo('/live-ticket')).toHaveLength(2);
    lastSocket().serverState({ status: 'ready', controller: 'agent' });
    expect(screen.getByTestId('computer-status')).toHaveTextContent('Trực tiếp');

    lastSocket().serverClose(4404);
    expect(screen.getByTestId('computer-status')).toHaveTextContent('Đã kết thúc');
    expect(screen.queryByRole('button', { name: 'Tiếp quản' })).toBeNull();
    await new Promise((resolve) => setTimeout(resolve, 600));
    expect(FakeSocket.instances).toHaveLength(2);
  });

  it('says when too many people watch, without retrying on its own', async () => {
    computerApi();
    render(<WithDirectory><ComputerLiveView session={session()} devUser={MANAGER} onSessionChange={vi.fn()} /></WithDirectory>);
    await waitFor(() => expect(FakeSocket.instances).toHaveLength(1));
    lastSocket().serverClose(4429);
    expect(screen.getByTestId('computer-status')).toHaveTextContent('Không kết nối được');
    expect(screen.getByText(/quá nhiều người xem/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Thử lại/ }));
    await waitFor(() => expect(FakeSocket.instances).toHaveLength(2));
  });

  it('opens the waiting request from the "Needs you" label when the host can, otherwise only shows it', async () => {
    computerApi();
    const openPending = vi.fn();
    const view = render(<WithDirectory><ComputerLiveView session={session({ waiting_for_user: true })} devUser={MANAGER}
      onSessionChange={vi.fn()} onOpenPending={openPending} /></WithDirectory>);
    fireEvent.click(await screen.findByRole('button', { name: 'Cần bạn: mở yêu cầu đang chờ' }));
    expect(openPending).toHaveBeenCalledTimes(1);
    view.unmount();
    render(<WithDirectory><ComputerLiveView session={session({ waiting_for_user: true })} devUser={MANAGER}
      onSessionChange={vi.fn()} /></WithDirectory>);
    expect(await screen.findByText('Cần bạn')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Cần bạn/ })).toBeNull();
  });
});

describe('ComputerFixSteps', () => {
  it('offers the fixes in order and recovers or resets the computer', async () => {
    const api = stubFetch((url) => {
      if (url.endsWith('/end')) return jsonResponse({ ended: true, session: session({ status: 'ended' }) });
      if (url.includes('/agents/sample-orchestrator/reset')) return jsonResponse({ sessions: 1, profiles: 1, logins: 0 });
      return undefined;
    });
    const onSessionChange = vi.fn();
    const onReopen = vi.fn();
    render(<WithDirectory><ComputerFixSteps session={session()} devUser={MANAGER} onRetry={vi.fn()} onReopen={onReopen}
      onSessionChange={onSessionChange} /></WithDirectory>);
    const steps = within(screen.getByTestId('computer-fix-steps')).getAllByRole('button').map((button) => button.textContent);
    expect(steps).toEqual(['Thử lại', 'Mở lại', 'Cập nhật', 'Khôi phục', 'Đặt lại']);

    fireEvent.click(screen.getByTestId('computer-fix-recover'));
    await waitFor(() => expect(onSessionChange).toHaveBeenCalledWith(expect.objectContaining({ status: 'ended' })));

    fireEvent.click(screen.getByTestId('computer-fix-reset'));
    fireEvent.click(await screen.findByTestId('computer-reset-confirm'));
    await waitFor(() => expect(api.callsTo('/reset')).toHaveLength(1));
    expect(api.callsTo('/reset')[0].body).toEqual({ logins: false });
    await waitFor(() => expect(onReopen).toHaveBeenCalled());
  });
});

describe('SignInForm', () => {
  const fields = {
    url: 'https://shop.example/login', origin: 'https://shop.example',
    fields: [{ field_id: 'f_1', label: 'Email', kind: 'username' }, { field_id: 'f_2', label: 'Mật khẩu', kind: 'password' }],
    saved_logins: [{ login_id: LOGIN_ID, agent_id: 'sample-orchestrator', origin: 'https://shop.example',
      username_hint: 'an•••@example.com', created_at: NOW, last_used_at: null }],
  };

  it('types values into the page once, clears them and saves securely only when asked', async () => {
    let attempt = 0;
    const api = stubFetch((url) => {
      if (url.endsWith('/sign-in/fields')) return jsonResponse(fields);
      if (url.endsWith('/sign-in')) {
        attempt += 1;
        return attempt === 1 ? errorResponse(409, 'page_changed', 'Trang đã đổi')
          : jsonResponse({ filled: 2, submitted: true, saved_login: fields.saved_logins[0] });
      }
      return undefined;
    });
    render(<SignInForm sessionId={SESSION_ID} devUser={MANAGER} site="shop.example" />);
    const email = await screen.findByLabelText('Email');
    const password = screen.getByLabelText('Mật khẩu');
    expect(password).toHaveAttribute('type', 'password');
    const save = screen.getByTestId('computer-save-login');
    expect(save).toBeDisabled();
    fireEvent.change(email, { target: { value: 'an@example.com' } });
    fireEvent.change(password, { target: { value: 's3cret!' } });
    expect(save).toBeEnabled();
    fireEvent.click(save);

    // Trang đổi giữa chừng: không gõ gì, đọc lại ô.
    fireEvent.click(screen.getByTestId('computer-sign-in-submit'));
    expect(await screen.findByText(/Trang vừa đổi/)).toBeInTheDocument();
    await waitFor(() => expect(api.callsTo('/sign-in/fields')).toHaveLength(2));

    fireEvent.change(await screen.findByLabelText('Email'), { target: { value: 'an@example.com' } });
    fireEvent.change(screen.getByLabelText('Mật khẩu'), { target: { value: 's3cret!' } });
    // Đọc lại ô thì lựa chọn lưu cũng về mặc định: người chọn lại cho trang mới.
    expect(screen.getByTestId('computer-save-login')).not.toBeChecked();
    fireEvent.click(screen.getByTestId('computer-save-login'));
    fireEvent.click(screen.getByTestId('computer-sign-in-submit'));
    expect(await screen.findByText('Đã điền 2 ô và gửi đăng nhập. Đã lưu bảo mật.')).toBeInTheDocument();
    const sent = api.calls.filter((call) => call.url.endsWith('/sign-in'));
    expect(sent[1].body).toEqual({ origin: 'https://shop.example', values: { f_1: 'an@example.com', f_2: 's3cret!' },
      submit: true, save: true });
    // Write-only: giá trị không còn trên màn hình sau khi gửi.
    expect(screen.getByLabelText('Email')).toHaveValue('');
    expect(screen.getByLabelText('Mật khẩu')).toHaveValue('');
    expect(document.body.textContent).not.toContain('s3cret!');
  });

  it('fills a saved password only after the person confirms it', async () => {
    const api = stubFetch((url) => {
      if (url.endsWith('/sign-in/fields')) return jsonResponse(fields);
      if (url.endsWith('/sign-in/saved')) return jsonResponse({ filled: 2, submitted: true, saved_login: null });
      return undefined;
    });
    render(<SignInForm sessionId={SESSION_ID} devUser={MANAGER} site="shop.example" />);
    fireEvent.click(await screen.findByRole('button', { name: 'Dùng mật khẩu đã lưu: an•••@example.com' }));
    expect(api.callsTo('/sign-in/saved')).toHaveLength(0);
    expect(screen.getByText('Điền mật khẩu đã lưu của an•••@example.com vào shop.example và đăng nhập?')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('computer-saved-login-confirm'));
    await waitFor(() => expect(api.callsTo('/sign-in/saved')).toHaveLength(1));
    expect(api.callsTo('/sign-in/saved')[0].body).toEqual({ login_id: LOGIN_ID, submit: true });
  });
});

describe('ApprovalPanel computer steps', () => {
  const FUTURE = new Date(Date.now() + 3_600_000).toISOString();
  function stepApproval(computer: ComputerStepView): ApprovalView {
    return {
      proposal_id: 'run-9:step', revision: 1, version: 1, run_id: 'run-9', status: 'pending', approver_ref: MANAGER,
      action: 'step.approval', recipient_ref: MANAGER, candidates: [], content_digest: 'digest', expires_at: FUTURE,
      source_refs: [], effect_ref: null, kind: 'step',
      step: { description: computer.description, reason: 'x', origin: 'agent_request', agent_ref: 'sample-orchestrator',
        action: null, corpus_refs: [], computer },
      canonical_payload: { title: 'Máy tính', summary: computer.description },
    } as ApprovalView;
  }
  const base: ComputerStepView = {
    kind: 'action', action_id: ACTION_ID, session_id: SESSION_ID, tool: 'browser', member: 'left_click',
    url: 'https://shop.example/cart', title: 'Giỏ hàng', domain: 'shop.example', origin: 'https://shop.example',
    target_name: 'Đặt hàng', highlight: { x: 100, y: 200, width: 120, height: 40 }, reason: 'verb',
    reason_detail: 'động từ “đặt hàng”', handoff_kind: null, description: 'bấm “Đặt hàng”', viewport: [1280, 800],
  };

  it('action: picture with the element framed, site and reason; allow / deny / do differently', async () => {
    const view = stepApproval(base);
    const api = stubFetch((url) => {
      if (url.endsWith(`/approvals/${encodeURIComponent(view.proposal_id)}`)) return jsonResponse(view);
      if (url.includes('/screenshot')) return new Response('jpeg', { headers: { 'content-type': 'image/jpeg' } });
      if (url.includes('/decisions')) {
        return jsonResponse({ decision_id: 'd1', proposal_id: view.proposal_id, proposal_revision: 1, choice: 'approve',
          processing_status: 'accepted' }, 202);
      }
      return undefined;
    });
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:shot'), revokeObjectURL: vi.fn() }));
    render(<WithDirectory><ApprovalPanel proposalId={view.proposal_id} devUser={MANAGER} onClose={vi.fn()} /></WithDirectory>);
    const card = await screen.findByTestId('computer-step');
    expect(card).toHaveTextContent('Điều phối mẫu muốn bấm “Đặt hàng”');
    expect(screen.getByTestId('computer-step-site')).toHaveTextContent('shop.example');
    expect(screen.getByTestId('computer-step-reason')).toHaveTextContent('Nút có chữ như gửi, đăng, mua, xoá');
    expect(await screen.findByTestId('computer-screenshot')).toHaveAttribute('src', 'blob:shot');
    expect(screen.getByTestId('computer-highlight')).toHaveStyle({ left: '7.8125%', top: '25%' });
    expect(api.callsTo(`/computer/actions/${ACTION_ID}/screenshot`)).toHaveLength(1);
    const choices = screen.getAllByRole('radio').map((radio) => radio.closest('label')?.textContent ?? '');
    expect(choices.map((text) => text.split('Agent')[0])).toEqual(['Cho phép', 'Không cho phép', 'Làm cách khác']);
    fireEvent.click(screen.getByLabelText(/Cho phép/, { selector: 'input[value="approve"]' }));
    fireEvent.click(screen.getByRole('button', { name: 'Cho phép bước này' }));
    await waitFor(() => expect(api.callsTo('/decisions')).toHaveLength(1));
    expect(api.callsTo('/decisions')[0].body).toMatchObject({ choice: 'approve' });
  });

  it('sign-in: private form or take over, and only Done or Skip', async () => {
    const view = stepApproval({ ...base, kind: 'sign_in', member: 'request_sign_in', reason: null, highlight: null,
      reason_detail: 'Cần đăng nhập để xem đơn hàng', target_name: '' });
    stubFetch((url) => {
      if (url.endsWith(`/approvals/${encodeURIComponent(view.proposal_id)}`)) return jsonResponse(view);
      if (url.endsWith('/sign-in/fields')) {
        return jsonResponse({ url: base.url, origin: base.origin, fields: [{ field_id: 'f_1', label: 'Email', kind: 'username' }],
          saved_logins: [] });
      }
      if (url.endsWith(`/computer/sessions/${SESSION_ID}`)) return jsonResponse(session({ waiting_for_user: true }));
      if (url.endsWith('/live-ticket')) return jsonResponse({ ticket: 't', expires_in: 60, path: `/api/v1/computer/sessions/${SESSION_ID}/live` });
      return undefined;
    });
    render(<WithDirectory><ApprovalPanel proposalId={view.proposal_id} devUser={MANAGER} onClose={vi.fn()} /></WithDirectory>);
    expect(await screen.findByTestId('computer-step')).toHaveTextContent('cần bạn đăng nhập vào shop.example');
    expect(screen.getByText('Cần đăng nhập để xem đơn hàng')).toBeInTheDocument();
    expect(await screen.findByLabelText('Email')).toBeInTheDocument();
    const choices = screen.getAllByRole('radio').map((radio) => (radio as HTMLInputElement).value);
    expect(choices).toEqual(['approve', 'reject']);
    expect(screen.getByText('Xong, tiếp tục', { selector: 'span' })).toBeInTheDocument();
    expect(screen.getByText('Bỏ qua', { selector: 'span' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Tiếp quản để đăng nhập' }));
    expect(await screen.findByTestId('computer-live')).toBeInTheDocument();
    await waitFor(() => expect(FakeSocket.instances).toHaveLength(1));
  });
});

describe('ComputerPolicySettings', () => {
  const policy = { mode: 'allow_all', allow: [], deny: ['bad.example'], ask: [], version: 3, deployment_deny: ['metadata.example'] };

  it('saves the whole policy with its version and explains a conflicting edit', async () => {
    let saves = 0;
    const api = stubFetch((url, init) => {
      if (url.endsWith('/computer/policy') && (init?.method ?? 'GET') === 'GET') return jsonResponse(policy);
      if (url.endsWith('/computer/policy')) {
        saves += 1;
        return saves === 1 ? errorResponse(409, 'version_conflict', 'stale') : jsonResponse({ ...policy, version: 4 });
      }
      if (url.includes('/computer/sessions')) return jsonResponse({ items: [] });
      return undefined;
    });
    render(<WithDirectory><ComputerPolicySettings devUser={MANAGER} /></WithDirectory>);
    const deny = await screen.findByTestId('computer-policy-deny');
    expect(deny).toHaveValue('bad.example');
    expect(screen.getByText(/metadata\.example/)).toBeInTheDocument();
    expect(screen.queryByTestId('computer-policy-allow')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Chỉ site được phép' }));
    fireEvent.change(screen.getByTestId('computer-policy-allow'), { target: { value: 'Shop.example\n\n*.docs.example, shop.example' } });
    fireEvent.click(screen.getByTestId('computer-policy-save'));
    expect(await screen.findByText(/Một quản trị viên khác vừa đổi chính sách/)).toBeInTheDocument();
    const [put] = api.calls.filter((call) => call.method === 'PUT');
    expect(put.body).toEqual({ mode: 'allowlist', allow: ['shop.example', '*.docs.example'], deny: ['bad.example'], ask: [],
      expected_version: 3 });
    fireEvent.click(screen.getByTestId('computer-policy-save'));
    await waitFor(() => expect(api.calls.filter((call) => call.method === 'PUT')).toHaveLength(2));
  });
});

// Spec 140 G26: lớp hoàn thiện của máy tính agent.
describe('máy tính agent: hoàn thiện (G26)', () => {
  it('"Cần bạn" không hiện khi bạn đang điều khiển mà không có yêu cầu đang chờ; có yêu cầu thì vẫn là nút', async () => {
    computerApi();
    const held = session({ controller: 'user', waiting_for_user: true });
    const { rerender } = render(<WithDirectory>
      <ComputerLiveView session={held} devUser={MANAGER} onSessionChange={vi.fn()} />
    </WithDirectory>);
    await waitFor(() => expect(FakeSocket.instances).toHaveLength(1));
    lastSocket().serverState({ status: 'ready', controller: 'user', waiting_for_user: true });
    lastSocket().serverFrame();
    expect(screen.getByTestId('computer-controller')).toHaveTextContent('Bạn đang điều khiển');
    expect(screen.queryByText('Cần bạn')).toBeNull();
    const open = vi.fn();
    rerender(<WithDirectory>
      <ComputerLiveView session={held} devUser={MANAGER} onSessionChange={vi.fn()} onOpenPending={open} />
    </WithDirectory>);
    fireEvent.click(screen.getByRole('button', { name: 'Cần bạn: mở yêu cầu đang chờ' }));
    expect(open).toHaveBeenCalledTimes(1);
  });

  it('tiếp quản: nút Trả quyền ở đúng chỗ nút Tiếp quản, lời nhắc hiện bên dưới; khung hình theo chiều cao tối đa', async () => {
    computerApi();
    render(<WithDirectory>
      <ComputerLiveView session={session()} devUser={MANAGER} onSessionChange={vi.fn()} screenMaxHeight="calc(100dvh - 22rem)" />
    </WithDirectory>);
    await waitFor(() => expect(FakeSocket.instances).toHaveLength(1));
    lastSocket().serverState({ status: 'ready', controller: 'agent' });
    lastSocket().serverFrame();
    // jsdom rút gọn calc (1280/800 = 1.6), nên chỉ so các phần.
    const width = screen.getByTestId('computer-screen').parentElement!.style.width;
    expect(width).toMatch(/^min\(100%, .*calc\(100dvh - 22rem\)/);
    expect(width).toMatch(/1\.6|1280/);
    fireEvent.click(screen.getByRole('button', { name: 'Tiếp quản' }));
    const back = await screen.findByRole('button', { name: 'Trả quyền' });
    const hint = screen.getByText(/Chuột và bàn phím đang đi vào máy tính này/);
    expect(back.compareDocumentPosition(hint) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('phóng to: khung ra <body> trên thanh bên mà không dựng lại live view; thu nhỏ trả về chỗ cũ', async () => {
    computerApi((url) => {
      if (url.endsWith('/actions')) return jsonResponse({ items: [] });
      if (url.endsWith(`/computer/sessions/${SESSION_ID}`)) return jsonResponse(session());
      return undefined;
    });
    const { container } = render(<WithDirectory>
      <div data-testid="slot"><ComputerPanel sessionId={SESSION_ID} devUser={MANAGER} onClose={vi.fn()} /></div>
    </WithDirectory>);
    const live = await screen.findByTestId('computer-live');
    await waitFor(() => expect(FakeSocket.instances).toHaveLength(1));
    const panel = screen.getByTestId('computer-panel');
    expect(container.contains(panel)).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Phóng to' }));
    expect(container.contains(panel)).toBe(false);
    expect(panel.parentElement!.parentElement).toBe(document.body);
    expect(panel.parentElement).toHaveClass('fixed', 'inset-0', 'z-50');
    expect(screen.getByTestId('computer-live')).toBe(live);
    expect(FakeSocket.instances).toHaveLength(1);
    expect(screen.getByRole('button', { name: 'Thu nhỏ' })).toHaveFocus();
    fireEvent.click(screen.getByRole('button', { name: 'Thu nhỏ' }));
    expect(container.contains(panel)).toBe(true);
    expect(screen.getByTestId('computer-live')).toBe(live);
  });

  it('dòng trên dải hội thoại: đang điều khiển thì báo "Bạn đang điều khiển", không phải "Cần bạn"', () => {
    render(<WithDirectory>
      <ComputerStripLine session={session({ controller: 'user', waiting_for_user: true })} onOpen={vi.fn()} />
    </WithDirectory>);
    const line = screen.getByTestId('live-computer');
    expect(line).toHaveTextContent('Bạn đang điều khiển');
    expect(line).not.toHaveTextContent('Cần bạn');
  });
});
