import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApprovalModeContext, useApprovalModeState } from '../../api/useApprovalMode';
import { WorkspaceStreamContext, type NotificationListener, type WorkspaceStream } from '../../api/useWorkspaceStream';
import { DirectoryContext } from '../../api/useDirectory';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { MANAGER, WithDirectory, directoryValue } from '../../test/fixtures';
import { AccountContext, type Account } from './accountContext';
import { BrowserNotifier } from '../workspace/BrowserNotifier';
import { NotificationSettings } from './NotificationSettings';
import { PreferencesSettings } from './PreferencesSettings';
import i18n from '../../i18n';

/** Dữ liệu tổng hợp theo contract `/api/v1/me/preferences` (Spec 140 §5); không phải dữ liệu thật. */
const DEFAULT_NOTIFICATIONS = {
  channels: { in_app: true as const, email: true, browser: false },
  categories: {
    approvals: { email: true, browser: true }, questions: { email: true, browser: true },
    task_results: { email: false, browser: true }, mentions: { email: false, browser: true },
    tickets: { email: true, browser: true }, routines: { email: false, browser: false },
  },
};
const PREFS = {
  approval_mode: 'auto', effective_approval_mode: 'auto', org_auto_mode_disabled: false, calendar_freebusy_shared: true,
  locale: null, notification_preferences: DEFAULT_NOTIFICATIONS, version: 4,
};

function preferencesStub(view: Record<string, unknown> = PREFS,
  extra?: (url: string, init?: RequestInit) => Response | undefined) {
  return stubFetch((url, init) => {
    if (url.endsWith('/api/v1/me/preferences')) {
      if (init?.method !== 'PUT') return jsonResponse(view);
      const body = JSON.parse(String(init.body));
      return jsonResponse({ ...view, ...body, notification_preferences: body.notification_preferences
        ? { ...body.notification_preferences, channels: { in_app: true, ...body.notification_preferences.channels } }
        : view.notification_preferences, version: (view.version as number) + 1 });
    }
    return extra?.(url, init);
  });
}

function WithPreferences({ children }: { children: ReactNode }) {
  const state = useApprovalModeState(MANAGER);
  return <ApprovalModeContext.Provider value={state}>{children}</ApprovalModeContext.Provider>;
}

/** Notification API giả: quyền hiện tại, `requestPermission` trả `next`, các thông báo đã hiện. */
function stubNotificationApi(permission: NotificationPermission, next: NotificationPermission = permission) {
  const shown: Array<{ title: string; options?: NotificationOptions; instance: { onclick: (() => void) | null } }> = [];
  class FakeNotification {
    static permission = permission;
    static requestPermission = vi.fn(async () => { FakeNotification.permission = next; return next; });
    onclick: (() => void) | null = null;
    close = vi.fn();
    constructor(title: string, options?: NotificationOptions) { shown.push({ title, options, instance: this }); }
  }
  vi.stubGlobal('Notification', FakeNotification);
  return { shown, FakeNotification };
}

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe('NotificationSettings (Spec 140 §5)', () => {
  it('tắt email gửi bản đầy đủ kênh × nhóm; nhóm của kênh đang tắt không bấm được', async () => {
    stubNotificationApi('default');
    const stub = preferencesStub();
    render(<WithPreferences><NotificationSettings /></WithPreferences>);
    const email = await screen.findByRole('switch', { name: 'Email' });
    expect(email).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByRole('switch', { name: 'Trong app' })).toBeDisabled();
    expect(screen.getByRole('checkbox', { name: 'Email: Phê duyệt' })).toBeChecked();
    // Kênh trình duyệt đang tắt: cột trình duyệt không bấm được.
    expect(screen.getByRole('checkbox', { name: 'Trình duyệt: Phê duyệt' })).toBeDisabled();

    fireEvent.click(email);
    await waitFor(() => expect(stub.calls.some((call) => call.method === 'PUT')).toBe(true));
    expect(stub.calls.find((call) => call.method === 'PUT')?.body).toEqual({
      expected_version: 4,
      notification_preferences: { channels: { email: false, browser: false }, categories: DEFAULT_NOTIFICATIONS.categories },
    });
    await waitFor(() => expect(screen.getByRole('checkbox', { name: 'Email: Phê duyệt' })).toBeDisabled());
  });

  it('bật trình duyệt: xin quyền, cho phép thì lưu; nhóm đổi được', async () => {
    const { FakeNotification } = stubNotificationApi('default', 'granted');
    const stub = preferencesStub();
    render(<WithPreferences><NotificationSettings /></WithPreferences>);
    fireEvent.click(await screen.findByRole('switch', { name: 'Thông báo trình duyệt' }));
    await waitFor(() => expect(stub.calls.some((call) => call.method === 'PUT')).toBe(true));
    expect(FakeNotification.requestPermission).toHaveBeenCalledTimes(1);
    const puts = () => stub.calls.filter((call) => call.method === 'PUT').map((call) => call.body as {
      notification_preferences: typeof DEFAULT_NOTIFICATIONS });
    expect(puts()[0].notification_preferences.channels).toEqual({ email: true, browser: true });
    const routines = screen.getByRole('checkbox', { name: 'Trình duyệt: Lịch chạy' });
    await waitFor(() => expect(routines).toBeEnabled());
    fireEvent.click(routines);
    await waitFor(() => expect(stub.calls.filter((call) => call.method === 'PUT')).toHaveLength(2));
    expect(puts()[1].notification_preferences.categories.routines).toEqual({ email: false, browser: true });
  });

  it('trình duyệt chặn: không lưu, nói cách mở lại; không hỗ trợ: công tắc khóa', async () => {
    stubNotificationApi('default', 'denied');
    const stub = preferencesStub();
    const { unmount } = render(<WithPreferences><NotificationSettings /></WithPreferences>);
    fireEvent.click(await screen.findByRole('switch', { name: 'Thông báo trình duyệt' }));
    expect(await screen.findByText(/Trình duyệt đang chặn thông báo của cAI/)).toBeInTheDocument();
    expect(stub.calls.some((call) => call.method === 'PUT')).toBe(false);
    unmount();

    vi.unstubAllGlobals();
    // @ts-expect-error — trình duyệt không có Notification API.
    delete window.Notification;
    preferencesStub();
    render(<WithPreferences><NotificationSettings /></WithPreferences>);
    expect(await screen.findByRole('switch', { name: 'Thông báo trình duyệt' })).toBeDisabled();
    expect(screen.getByText(/Trình duyệt này không hỗ trợ thông báo/)).toBeInTheDocument();
  });
});

/** Tài khoản tổng hợp của người mẫu (chỉ `devUser` được đọc ở đây). */
const ACCOUNT = { devUser: MANAGER, authMethod: 'dev', googleEmail: null, orgs: [], onLogout: () => {} } as unknown as Account;
const BROWSER_ON = { ...PREFS, notification_preferences: { ...DEFAULT_NOTIFICATIONS,
  channels: { ...DEFAULT_NOTIFICATIONS.channels, browser: true } } };

describe('NotificationSettings — thiết bị nhận push, agent đã tắt (Spec 168)', () => {
  it('kênh trình duyệt bật: danh sách thiết bị (thiết bị này, lần gửi, lỗi), gỡ một thiết bị rồi đọc lại', async () => {
    stubNotificationApi('granted');
    window.localStorage.setItem(`cai.pushSubscription:${MANAGER}`, 'psub_here');
    let devices = [
      { subscription_id: 'psub_here', label: 'Chrome · Windows', created_at: '2026-10-20T06:00:00Z',
        last_sent_at: '2026-10-22T05:00:00Z', last_error: null },
      { subscription_id: 'psub_phone', label: 'Chrome · Android', created_at: '2026-10-21T06:00:00Z',
        last_sent_at: null, last_error: 'http_500' },
    ];
    const stub = preferencesStub(BROWSER_ON, (url, init) => {
      if (url.endsWith('/api/v1/push/config')) return jsonResponse({ enabled: true, public_key: 'BPub' });
      if (url.endsWith('/api/v1/push/subscriptions')) return jsonResponse({ items: devices });
      if (url.endsWith('/api/v1/push/subscriptions/psub_phone') && init?.method === 'DELETE') {
        devices = devices.filter((item) => item.subscription_id !== 'psub_phone');
        return new Response(null, { status: 204 });
      }
      if (url.endsWith('/api/v1/muted-agents')) return jsonResponse({ agent_ids: [], max_muted: 200 });
      return undefined;
    });
    render(<AccountContext.Provider value={ACCOUNT}><WithPreferences><NotificationSettings /></WithPreferences></AccountContext.Provider>);
    const list = await screen.findByRole('list', { name: 'Danh sách thiết bị nhận thông báo' });
    expect(within(list).getByText('Thiết bị này')).toBeInTheDocument();
    expect(within(list).getByText('Lần gửi gần nhất không tới được thiết bị này.')).toBeInTheDocument();
    // jsdom không có service worker/PushManager: nói rõ, không có nút nhận trên thiết bị này.
    expect(screen.getByText('Trình duyệt này không nhận được thông báo khi đã đóng tab.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Nhận trên thiết bị này' })).not.toBeInTheDocument();

    fireEvent.click(within(list).getByRole('button', { name: 'Gỡ Chrome · Android' }));
    await waitFor(() => expect(within(list).queryByText('Chrome · Android')).not.toBeInTheDocument());
    expect(stub.calls.filter((call) => call.method === 'DELETE').map((call) => call.url)).toEqual([
      expect.stringContaining('/api/v1/push/subscriptions/psub_phone')]);
    expect(window.localStorage.getItem(`cai.pushSubscription:${MANAGER}`)).toBe('psub_here');
  });

  it('server chưa bật web push hoặc kênh trình duyệt tắt: không có phần thiết bị', async () => {
    stubNotificationApi('granted');
    preferencesStub(BROWSER_ON, (url) => {
      if (url.endsWith('/api/v1/push/config')) return jsonResponse({ enabled: false, public_key: null });
      if (url.endsWith('/api/v1/muted-agents')) return jsonResponse({ agent_ids: [], max_muted: 200 });
      return undefined;
    });
    render(<AccountContext.Provider value={ACCOUNT}><WithPreferences><NotificationSettings /></WithPreferences></AccountContext.Provider>);
    expect(await screen.findByText('Chưa tắt agent nào. Tắt trong hồ sơ của agent.')).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Thiết bị nhận thông báo' })).not.toBeInTheDocument();
  });

  it('agent đã tắt: hiện tên, bật lại thì lưu danh sách mới', async () => {
    stubNotificationApi('default');
    let muted = ['sample-orchestrator'];
    const stub = preferencesStub(PREFS, (url, init) => {
      if (url.endsWith('/api/v1/muted-agents')) {
        if (init?.method === 'PUT') muted = (JSON.parse(String(init.body)) as { agent_ids: string[] }).agent_ids;
        return jsonResponse({ agent_ids: muted, max_muted: 200 });
      }
      return undefined;
    });
    render(
      <AccountContext.Provider value={ACCOUNT}>
        <WithDirectory><WithPreferences><NotificationSettings /></WithPreferences></WithDirectory>
      </AccountContext.Provider>,
    );
    fireEvent.click(await screen.findByRole('button', { name: 'Bật lại thông báo của Điều phối mẫu' }));
    expect(await screen.findByText('Chưa tắt agent nào. Tắt trong hồ sơ của agent.')).toBeInTheDocument();
    expect(stub.calls.find((call) => call.method === 'PUT' && call.url.endsWith('/muted-agents'))?.body).toEqual({ agent_ids: [] });
  });
});

describe('PreferencesSettings — ngôn ngữ lưu vào tài khoản (Spec 140 D7)', () => {
  it('chọn English thì PUT locale en', async () => {
    const stub = preferencesStub();
    render(<WithPreferences><PreferencesSettings /></WithPreferences>);
    await waitFor(() => expect(stub.calls.some((call) => call.method === 'GET')).toBe(true));
    await screen.findByRole('radio', { name: 'English' });
    // Đợi bản server về (loaded) rồi mới đổi, để có version.
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
    try {
      fireEvent.click(screen.getByRole('radio', { name: 'English' }));
      await waitFor(() => expect(stub.calls.find((call) => call.method === 'PUT')?.body)
        .toEqual({ expected_version: 4, locale: 'en' }));
    } finally {
      await act(async () => { await i18n.changeLanguage('vi'); });
      window.localStorage.removeItem('cai-language');
    }
  });
});

describe('PreferencesSettings — múi giờ lưu vào tài khoản (Spec 140 §8c)', () => {
  it('chọn Asia/Tokyo thì PUT timezone; "Theo trình duyệt" gửi chuỗi rỗng', async () => {
    const stub = preferencesStub();
    render(<WithPreferences><PreferencesSettings /></WithPreferences>);
    const select = await screen.findByRole('combobox', { name: 'Múi giờ' });
    await waitFor(() => expect(select).not.toBeDisabled());
    expect(select).toHaveValue('');
    expect(screen.getByRole('option', { name: /^Theo trình duyệt \(/ })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: /^Asia\/Tokyo \(UTC\+9\)$/ })).toBeInTheDocument();
    fireEvent.change(select, { target: { value: 'Asia/Tokyo' } });
    await waitFor(() => expect(stub.calls.find((call) => call.method === 'PUT')?.body)
      .toEqual({ expected_version: 4, timezone: 'Asia/Tokyo' }));
    await waitFor(() => expect(select).toHaveValue('Asia/Tokyo'));
    expect(screen.getByTestId('time-zone-now')).toHaveTextContent('(UTC+9)');
    fireEvent.change(select, { target: { value: '' } });
    await waitFor(() => expect(stub.calls.filter((call) => call.method === 'PUT').at(-1)?.body)
      .toEqual({ expected_version: 5, timezone: '' }));
  });
});

describe('BrowserNotifier (Spec 140 D9)', () => {
  function streamWith(listeners: Set<NotificationListener>): WorkspaceStream {
    return {
      revision: 0, status: 'live', retry: () => {}, subscribeAnswerDeltas: () => () => {},
      subscribeReasoningDeltas: () => () => {}, subscribeActivity: () => () => {}, subscribeTyping: () => () => {},
      subscribePlanDrafting: () => () => {},
      subscribeNotifications: (listener) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    };
  }
  const unread = (id: string, kind: string, category: string) => ({
    notification_id: id, kind, category, target_ref: `prp-${id}`, sequence: 1, summary: `Cần duyệt ${id}`,
    read_at: null, created_at: '2026-10-21T08:00:00Z',
  });

  it('không ở trên tab: hiện thông báo của nhóm đã bật, bấm thì mở đúng chỗ; nhóm tắt thì không', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const { shown } = stubNotificationApi('granted');
      vi.spyOn(document, 'hasFocus').mockReturnValue(false);
      vi.spyOn(window, 'focus').mockImplementation(() => {});
      const prefs = { ...PREFS, notification_preferences: { ...DEFAULT_NOTIFICATIONS,
        channels: { in_app: true, email: true, browser: true } } };
      preferencesStub(prefs, (url) => url.includes('/api/v1/notifications')
        ? jsonResponse({ items: [unread('n1', 'approval.requested', 'approvals'), unread('n2', 'routine.alert', 'routines')] })
        : undefined);
      const listeners = new Set<NotificationListener>();
      const onOpen = vi.fn();
      render(
        <DirectoryContext.Provider value={directoryValue()}>
          <WorkspaceStreamContext.Provider value={streamWith(listeners)}>
            <WithPreferences><BrowserNotifier devUser={MANAGER} onOpen={onOpen} /></WithPreferences>
          </WorkspaceStreamContext.Provider>
        </DirectoryContext.Provider>);
      await waitFor(() => expect(listeners.size).toBe(1));
      act(() => { for (const listener of listeners) { listener('n1'); listener('n2'); } });
      await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
      await waitFor(() => expect(shown).toHaveLength(1));
      expect(shown[0].title).toBe('Yêu cầu phê duyệt');
      expect(shown[0].options).toMatchObject({ body: 'Cần duyệt n1', tag: 'n1' });
      shown[0].instance.onclick?.();
      expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ notification_id: 'n1' }));
    } finally {
      vi.useRealTimers();
    }
  });

  it('đang ở trên tab hoặc kênh trình duyệt tắt: không hiện gì', async () => {
    const { shown } = stubNotificationApi('granted');
    vi.spyOn(document, 'hasFocus').mockReturnValue(true);
    const stub = preferencesStub(PREFS, () => jsonResponse({ items: [unread('n1', 'approval.requested', 'approvals')] }));
    const listeners = new Set<NotificationListener>();
    render(
      <WorkspaceStreamContext.Provider value={streamWith(listeners)}>
        <WithPreferences><BrowserNotifier devUser={MANAGER} onOpen={vi.fn()} /></WithPreferences>
      </WorkspaceStreamContext.Provider>);
    await waitFor(() => expect(stub.calls.some((call) => call.url.endsWith('/me/preferences'))).toBe(true));
    // Kênh trình duyệt tắt (mặc định): không đăng ký nghe stream.
    expect(listeners.size).toBe(0);
    expect(shown).toHaveLength(0);
  });
});
