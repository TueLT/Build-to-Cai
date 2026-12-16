import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ConnectionNeeded, ConnectorConsentView, RunActivityItem } from '../../api/client';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { ConnectCards } from './ConnectCard';
import { consentAnswered, consentNeeds } from './ConsentCard';
import { MyConsentsSection } from './MyConsents';
import { OAUTH_RETURN_MESSAGE } from './connectWindow';

/** Dữ liệu tổng hợp theo contract `GET /runs/{id}/activity` và `/connectors/my/consents` (Spec 164); không phải dữ liệu thật. */
const ME = 'user-a-head';
const CONVERSATION = 'conv-consent-1';
const T0 = '2026-10-22T08:00:00Z';
const T1 = '2026-10-22T08:05:00Z';

function step(id: string, need: ConnectionNeeded | null, at = T0): RunActivityItem {
  return { step_id: id, run_id: 'run-root', agent_ref: 'kb-researcher', kind: 'tool_call', status: need ? 'error' : 'ok',
    tool_id: 'personal_drive_search', started_at: at, connection_needed: need } as RunActivityItem;
}
const NEED: ConnectionNeeded = { connector_id: 'notes-personal', connector_name: 'Sổ ghi chú', account: 'user',
  reason: 'consent', agent_id: 'kb-researcher', agent_name: 'Trợ lý tra cứu' };
const ACCOUNT = { account_id: 'a'.repeat(16), label: 'chu-shop@example.test', default: true, status: 'connected',
  health: 'ok', legacy: false, write_access: true, scopes: [], missing_scopes: [] };

function consent(over: Partial<ConnectorConsentView>): ConnectorConsentView {
  return { consent_id: `ccon_${'0'.repeat(32)}`, connector_id: 'notes-personal', connector_name: 'Sổ ghi chú',
    agent_id: 'kb-researcher', agent_name: 'Trợ lý tra cứu', scope: 'always', conversation_id: null, expires_at: null,
    used: false, created_at: T0, ...over };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('consentNeeds / consentAnswered', () => {
  it('một thẻ mỗi (connector, agent); thẻ Kết nối không lấy dòng thiếu đồng ý', () => {
    const other = { ...NEED, agent_id: 'writer', agent_name: 'Người viết' };
    const notConnected = { ...NEED, reason: 'not_connected' as const };
    expect(consentNeeds([step('1', NEED), step('2', other), step('3', NEED, T1), step('4', notConnected)]))
      .toEqual([{ need: other, at: T0 }, { need: NEED, at: T1 }]);
  });

  it('đã trả lời: luôn cho phép agent hoặc mọi agent, hay một lần tạo sau lời gọi bị chặn', () => {
    const need = { need: NEED, at: T1 };
    expect(consentAnswered({ items: [], once: [] }, need)).toBe(false);
    expect(consentAnswered({ items: [consent({ agent_id: null })], once: [] }, need)).toBe(true);
    expect(consentAnswered({ items: [consent({ agent_id: 'writer' })], once: [] }, need)).toBe(false);
    const once = consent({ scope: 'once', conversation_id: CONVERSATION, used: true });
    expect(consentAnswered({ items: [], once: [{ ...once, created_at: T0 }] }, need)).toBe(false); // trước lời gọi
    expect(consentAnswered({ items: [], once: [{ ...once, created_at: T1 }] }, need)).toBe(true);
  });
});

describe('ConsentCards — thẻ "Cho phép" (Spec 164 §3)', () => {
  const SLOW = { timeout: 10_000 };

  it('chỉ người hỏi thấy; Chỉ lần này ghi đồng ý một lần của hội thoại, xong thì "Làm tiếp"', async () => {
    const fetchStub = stubFetch((url, init) => {
      if (url.includes('/connectors/my/consents')) return jsonResponse({ items: [], once: [] });
      if (url.endsWith('/connectors/my/notes-personal/accounts')) {
        return jsonResponse({ connector_id: 'notes-personal', accounts: [ACCOUNT], health: 'ok' });
      }
      if (url.endsWith('/connectors/my/notes-personal/consents') && init?.method === 'POST') {
        return jsonResponse(consent({ scope: 'once', conversation_id: CONVERSATION, created_at: T1 }), 201);
      }
      return undefined;
    });
    const onContinue = vi.fn();
    const { rerender } = render(<ConnectCards items={[step('1', NEED)]} devUser="someone-else" requester={ME}
      conversationId={CONVERSATION} onContinue={onContinue} />);
    expect(screen.queryByTestId('consent-card')).toBeNull();
    rerender(<ConnectCards items={[step('1', NEED)]} devUser={ME} requester={ME} conversationId={CONVERSATION}
      onContinue={onContinue} />);
    const card = await screen.findByRole('region', { name: 'Cho phép Trợ lý tra cứu dùng tài khoản Sổ ghi chú của bạn?' },
      SLOW);
    expect(card.textContent).toContain('Việc ghi vẫn chờ bạn duyệt');
    expect(screen.queryByTestId('connect-card')).toBeNull();
    expect((screen.getByRole('radio', { name: /Chỉ lần này/ }) as HTMLInputElement).checked).toBe(true);
    expect(fetchStub.callsTo('/connectors/my/consents')[0].url).toContain(`conversation_id=${CONVERSATION}`);
    fireEvent.click(screen.getByRole('button', { name: 'Cho phép' }));
    await screen.findByRole('region', { name: 'Đã cho phép Trợ lý tra cứu dùng Sổ ghi chú' }, SLOW);
    expect(fetchStub.callsTo('/notes-personal/consents')[0].body).toEqual({ agent_id: 'kb-researcher', scope: 'once',
      conversation_id: CONVERSATION });
    expect(screen.getByText('Cho lượt nhắn tới của bạn trong hội thoại này.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Làm tiếp' }));
    expect(onContinue).toHaveBeenCalledWith('Mình đã cho phép Trợ lý tra cứu dùng Sổ ghi chú, làm tiếp việc vừa rồi nhé.');
  });

  it('chưa có tài khoản: "Kết nối và cho phép" ghi đồng ý mọi agent rồi mở cửa sổ đăng nhập', async () => {
    let linked = false;
    const fetchStub = stubFetch((url, init) => {
      if (url.includes('/connectors/my/consents')) return jsonResponse({ items: [], once: [] });
      if (url.endsWith('/connectors/my/notes-personal/accounts')) {
        return jsonResponse({ connector_id: 'notes-personal', accounts: linked ? [ACCOUNT] : [], health: null });
      }
      if (url.endsWith('/connectors/my/notes-personal/consents') && init?.method === 'POST') {
        return jsonResponse(consent({ agent_id: null }), 201);
      }
      if (url.endsWith('/connectors/my/notes-personal/account-link') && init?.method === 'POST') {
        return jsonResponse({ connector_id: 'notes-personal', authorization_url: 'https://notes.example.test/consent' });
      }
      return undefined;
    });
    vi.spyOn(window, 'open').mockReturnValue({ closed: false } as Window);
    render(<ConnectCards items={[step('1', NEED)]} devUser={ME} requester={ME} conversationId={CONVERSATION} />);
    await screen.findByTestId('consent-card', {}, SLOW);
    fireEvent.click(screen.getByRole('radio', { name: 'Luôn cho phép mọi agent' }));
    fireEvent.click(screen.getByRole('button', { name: 'Kết nối và cho phép' }));
    await screen.findByText('Đang chờ bạn đăng nhập ở cửa sổ mới…');
    expect(fetchStub.callsTo('/notes-personal/consents')[0].body).toEqual({ agent_id: null, scope: 'always',
      conversation_id: null });
    linked = true;
    act(() => {
      window.dispatchEvent(new MessageEvent('message', { origin: window.location.origin,
        data: { type: OAUTH_RETURN_MESSAGE, connector: 'notes-personal', result: 'connected', reason: null } }));
    });
    await screen.findByRole('region', { name: 'Đã cho phép Trợ lý tra cứu dùng Sổ ghi chú' }, SLOW);
    expect(screen.getByText('Mọi agent, tới khi bạn thu hồi ở Cài đặt › Kết nối.')).toBeTruthy();
  });

  it('đã trả lời từ trước thì không vẽ; Bỏ qua không ghi consent và gửi agent tiếp tục không dùng tài khoản', async () => {
    const fetchStub = stubFetch((url) => {
      if (url.includes('/connectors/my/consents')) {
        return jsonResponse({ items: [], once: [consent({ scope: 'once', conversation_id: CONVERSATION, created_at: T1 })] });
      }
      if (url.endsWith('/connectors/my/notes-personal/accounts')) {
        return jsonResponse({ connector_id: 'notes-personal', accounts: [ACCOUNT], health: 'ok' });
      }
      return undefined;
    });
    const later = { ...NEED, agent_id: 'writer', agent_name: 'Người viết' };
    const onContinue = vi.fn();
    render(<ConnectCards items={[step('1', NEED), step('2', later)]} devUser={ME} requester={ME}
      conversationId={CONVERSATION} onContinue={onContinue} />);
    await screen.findByRole('region', { name: 'Cho phép Người viết dùng tài khoản Sổ ghi chú của bạn?' }, SLOW);
    expect(screen.getAllByTestId('consent-card')).toHaveLength(1); // thẻ của Trợ lý tra cứu đã trả lời
    fireEvent.click(screen.getByRole('button', { name: 'Bỏ qua' }));
    await screen.findByRole('region', { name: 'Đã bỏ qua: Người viết không dùng tài khoản Sổ ghi chú của bạn' }, SLOW);
    expect(screen.queryByRole('button')).toBeNull();
    expect(fetchStub.calls.filter((call) => call.method === 'POST')).toHaveLength(0);
    expect(onContinue).toHaveBeenCalledTimes(1);
    expect(onContinue).toHaveBeenCalledWith(
      'Mình không cho phép Người viết dùng tài khoản Sổ ghi chú trong việc này. Hãy tiếp tục việc vừa rồi mà không dùng tài khoản đó, không yêu cầu lại quyền này trong lượt này và nêu rõ phần nào không thể xác minh.',
    );
  });
});

describe('MyConsentsSection — Cài đặt › Kết nối (Spec 164 §4)', () => {
  it('nhóm theo connector, Thu hồi một dòng và Thu hồi tất cả', async () => {
    let items = [consent({}), consent({ consent_id: `ccon_${'1'.repeat(32)}`, agent_id: null, agent_name: null })];
    const fetchStub = stubFetch((url, init) => {
      if (url.endsWith('/connectors/my/consents') && init?.method === 'GET') return jsonResponse({ items, once: [] });
      if (url.includes('/connectors/my/consents') && init?.method === 'DELETE') {
        const id = url.split('/').pop();
        if (id === 'consents') {
          const revoked = items.length;
          items = [];
          return jsonResponse({ revoked });
        }
        items = items.filter((item) => item.consent_id !== id);
        return new Response(null, { status: 204 });
      }
      return undefined;
    });
    render(<MyConsentsSection devUser={ME} />);
    const group = await screen.findByRole('list', { name: 'Sổ ghi chú' });
    expect(group.textContent).toContain('Trợ lý tra cứu');
    expect(group.textContent).toContain('Mọi agent');
    fireEvent.click(screen.getByRole('button', { name: 'Thu hồi quyền dùng Sổ ghi chú của Trợ lý tra cứu' }));
    await waitFor(() => expect(screen.queryByText('Trợ lý tra cứu')).toBeNull());
    expect(fetchStub.callsTo(`/consents/ccon_${'0'.repeat(32)}`)).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Thu hồi tất cả' }));
    await screen.findByText('Chưa có agent nào được luôn cho phép. Agent sẽ hỏi trong hội thoại khi cần.');
  });
});
