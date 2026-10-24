import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { renderWithToaster } from '../../test/renderWithToaster';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ChatAppearanceSettings, ModelSettingsPanel } from './SettingsView';
import { SettingsView } from '../settings/SettingsPage';
import { PreferencesSettings } from '../settings/PreferencesSettings';
import { CHAT_LAYOUT_KEY, setChatLayout } from '../../lib/chatLayout';
import { CHAT_STYLE_KEY, setChatStyle } from '../../lib/chatStyle';
import { Sidebar } from './Sidebar';
import { DEV_PERSONAS } from '../../api/identities';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

/** Dữ liệu tổng hợp theo contract `/api/v1/settings/model` (Spec 033); không phải dữ liệu thật. */
const MANAGER = 'user-sample-manager';
const T0 = '2026-09-30T08:00:00Z';

const CLEARED = { max_output_tokens: null, model_ref: null, max_model_steps: null, tree_max_model_steps: null, reasoning_summary: null,
  max_tokens: null, tree_max_tokens: null, tree_max_seconds: null };

const VIEW = {
  ...CLEARED,
  effective_max_output_tokens: 4000, max_output_tokens_ceiling: 4000,
  effective_max_model_steps: 16, max_model_steps_ceiling: 16,
  effective_tree_max_model_steps: 48, tree_max_model_steps_ceiling: 48,
  effective_max_tokens: 400000, max_tokens_ceiling: 400000,
  effective_tree_max_tokens: 1200000, tree_max_tokens_ceiling: 1200000,
  effective_tree_max_seconds: 900, tree_max_seconds_ceiling: 900,
  effective_reasoning_summary: 'auto', default_reasoning_summary: 'auto', reasoning_summary_available: true,
  model_catalog: ['model-coordinator', 'model-specialist'],
  model_labels: { 'model-coordinator': 'gpt-5.6-luna', 'model-specialist': 'gpt-5.6-luna' },
  version: 2, updated_by: MANAGER, updated_at: T0,
};

const HISTORY = {
  items: [
    { ...CLEARED, version: 2, updated_by: MANAGER, updated_at: T0 },
    { ...CLEARED, max_output_tokens: 1200, model_ref: 'model-specialist', max_model_steps: 8, reasoning_summary: 'detailed',
      tree_max_seconds: 600, version: 1, updated_by: MANAGER, updated_at: T0 },
  ],
  next_cursor: null,
};

function settingsHandler(view: typeof VIEW, onPut?: (body: Record<string, unknown>) => Response) {
  return (url: string, init?: RequestInit) => {
    if (url.endsWith('/api/v1/settings/model/revisions')) return jsonResponse(HISTORY);
    if (!url.endsWith('/api/v1/settings/model')) return undefined;
    if (init?.method === 'PUT' && onPut) return onPut(JSON.parse(String(init.body)));
    return jsonResponse(view);
  };
}

describe('SettingsView (Spec 033)', () => {
  it('lưu token, model, budget và tóm tắt suy nghĩ kèm expected_version', async () => {
    let current = VIEW;
    const stub = stubFetch(settingsHandler(VIEW, (body) => {
      const { expected_version: _ignored, ...values } = body;
      current = { ...current, ...values, version: 3 } as typeof VIEW;
      return jsonResponse(current);
    }));
    renderWithToaster(<ModelSettingsPanel devUser={MANAGER} />);

    const tokens = await screen.findByRole('spinbutton', { name: /token đầu ra/ });
    const save = screen.getByRole('button', { name: 'Lưu cài đặt' });
    expect(save).toBeDisabled();

    fireEvent.change(tokens, { target: { value: '5000' } });
    expect(screen.getByText('Nhập số nguyên từ 1 đến 4000.')).toBeInTheDocument();
    expect(save).toBeDisabled();

    fireEvent.change(tokens, { target: { value: '1500' } });
    fireEvent.change(screen.getByRole('spinbutton', { name: /của một lượt chạy/ }), { target: { value: '8' } });
    fireEvent.change(screen.getByRole('spinbutton', { name: /Số lượt model tối đa của lượt chạy gồm agent con/ }), { target: { value: '6' } });
    expect(screen.getByText('Ngân sách của lượt chạy gồm agent con không được nhỏ hơn ngân sách một lượt chạy.')).toBeInTheDocument();
    expect(save).toBeDisabled();
    fireEvent.change(screen.getByRole('spinbutton', { name: /Số lượt model tối đa của lượt chạy gồm agent con/ }), { target: { value: '24' } });

    fireEvent.click(screen.getByRole('button', { name: /^Model\ áp\ dụng\ cho\ các\ agent(: |$)/ }));
    fireEvent.click(screen.getByRole('option', { name: /model-specialist/ }));
    fireEvent.click(screen.getByRole('button', { name: /^Chế\ độ\ tóm\ tắt\ suy\ nghĩ(: |$)/ }));
    fireEvent.click(screen.getByRole('option', { name: 'Tắt' }));
    fireEvent.click(save);

    expect(await screen.findByText('Đã lưu (phiên bản 3).')).toBeInTheDocument();
    const put = stub.calls.find((call) => call.method === 'PUT');
    expect(put?.body).toEqual({ expected_version: 2, max_output_tokens: 1500, model_ref: 'model-specialist',
      max_model_steps: 8, tree_max_model_steps: 24, reasoning_summary: 'off', max_tokens: null, tree_max_tokens: null,
      tree_max_seconds: null, auto_mode_disabled: false, compaction_soft_pct: 50, compaction_hard_pct: 75 });
    expect(put?.headers['Idempotency-Key']).toBeTruthy();
    // Sau khi lưu tải lại cả thiết lập lẫn lịch sử.
    await waitFor(() => expect(stub.callsTo('/settings/model/revisions')).toHaveLength(2));
  });

  it('lịch sử: "Dùng lại" điền giá trị bản cũ vào form, bấm Lưu mới áp dụng', async () => {
    const stub = stubFetch(settingsHandler(VIEW, () => jsonResponse({ ...VIEW, version: 3 })));
    renderWithToaster(<ModelSettingsPanel devUser={MANAGER} />);

    const history = await screen.findByRole('region', { name: 'Lịch sử thay đổi' });
    const items = await within(history).findAllByRole('listitem');
    expect(within(items[0]).getByText('Đang dùng')).toBeInTheDocument();
    expect(within(items[1]).getByText(/Model: model-specialist · Token: 1200 · Lượt model\/lượt chạy: 8 · Lượt model \(gồm agent con\): mặc định · Token\/lượt chạy: mặc định · Token \(gồm agent con\): mặc định · Giây \(gồm agent con\): 600 · Tóm tắt: Chi tiết/))
      .toBeInTheDocument();

    fireEvent.click(within(history).getByRole('button', { name: 'Dùng lại phiên bản 1' }));
    expect(screen.getByText(/Đã điền giá trị của phiên bản 1/)).toBeInTheDocument();
    expect(screen.getByRole('spinbutton', { name: /token đầu ra/ })).toHaveValue(1200);
    expect(stub.calls.some((call) => call.method === 'PUT')).toBe(false);

    fireEvent.click(screen.getByRole('button', { name: 'Lưu cài đặt' }));
    await screen.findByText('Đã lưu (phiên bản 3).');
    expect(stub.calls.find((call) => call.method === 'PUT')?.body).toEqual({
      expected_version: 2, max_output_tokens: 1200, model_ref: 'model-specialist', max_model_steps: 8,
      tree_max_model_steps: null, reasoning_summary: 'detailed', max_tokens: null, tree_max_tokens: null,
      tree_max_seconds: 600, auto_mode_disabled: false, compaction_soft_pct: 50, compaction_hard_pct: 75 });
  });

  it('ngưỡng tóm tắt hội thoại (Spec 055 §7): mặc định 50/75, cần 0 < mềm < cứng ≤ 100', async () => {
    const stub = stubFetch(settingsHandler({ ...VIEW, compaction_soft_pct: 50, compaction_hard_pct: 75 } as typeof VIEW,
      (body) => jsonResponse({ ...VIEW, ...body, version: 3 })));
    renderWithToaster(<ModelSettingsPanel devUser={MANAGER} />);

    const soft = await screen.findByRole('spinbutton', { name: 'Ngưỡng mềm (%)' });
    const hard = screen.getByRole('spinbutton', { name: 'Ngưỡng cứng (%)' });
    const save = screen.getByRole('button', { name: 'Lưu cài đặt' });
    expect(soft).toHaveValue(50);
    expect(hard).toHaveValue(75);
    fireEvent.change(soft, { target: { value: '80' } });
    expect(screen.getByText('Cần 0 < ngưỡng mềm < ngưỡng cứng ≤ 100.')).toBeInTheDocument();
    expect(save).toBeDisabled();
    fireEvent.change(hard, { target: { value: '90' } });
    fireEvent.click(save);
    await screen.findByText('Đã lưu (phiên bản 3).');
    expect(stub.calls.find((call) => call.method === 'PUT')?.body).toMatchObject({
      compaction_soft_pct: 80, compaction_hard_pct: 90 });
  });

  it('budget token và thời gian chạy (Spec 036): trần env, token cây không nhỏ hơn token một run', async () => {
    const stub = stubFetch(settingsHandler(VIEW, (body) => jsonResponse({ ...VIEW, ...body, version: 3 })));
    renderWithToaster(<ModelSettingsPanel devUser={MANAGER} />);

    const runTokens = await screen.findByRole('spinbutton', { name: 'Token tối đa mỗi lượt chạy (vào + ra)' });
    const treeTokens = screen.getByRole('spinbutton', { name: 'Token tối đa mỗi lượt chạy gồm agent con (vào + ra)' });
    const seconds = screen.getByRole('spinbutton', { name: /Thời gian chạy tối đa của lượt chạy gồm agent con/ });
    const save = screen.getByRole('button', { name: 'Lưu cài đặt' });
    expect(runTokens).toHaveAttribute('placeholder', '400000');

    fireEvent.change(seconds, { target: { value: '1000' } });
    expect(screen.getByText('Nhập số nguyên từ 1 đến 900.')).toBeInTheDocument();
    fireEvent.change(seconds, { target: { value: '300' } });
    fireEvent.change(runTokens, { target: { value: '200000' } });
    fireEvent.change(treeTokens, { target: { value: '100000' } });
    expect(screen.getByText('Token của lượt chạy gồm agent con không được nhỏ hơn token của một lượt chạy.')).toBeInTheDocument();
    expect(save).toBeDisabled();
    fireEvent.change(treeTokens, { target: { value: '600000' } });
    fireEvent.click(save);

    await screen.findByText('Đã lưu (phiên bản 3).');
    expect(stub.calls.find((call) => call.method === 'PUT')?.body).toMatchObject({
      max_tokens: 200000, tree_max_tokens: 600000, tree_max_seconds: 300 });
  });

  it('deployment tắt tóm tắt suy nghĩ: chỉ chọn được "Tắt"', async () => {
    stubFetch(settingsHandler({ ...VIEW, default_reasoning_summary: 'off', effective_reasoning_summary: 'off',
      reasoning_summary_available: false }));
    renderWithToaster(<ModelSettingsPanel devUser={MANAGER} />);

    fireEvent.click(await screen.findByRole('button', { name: /^Chế\ độ\ tóm\ tắt\ suy\ nghĩ(: |$)/ }));
    expect(screen.getByRole('option', { name: 'Chi tiết' })).toHaveAttribute('aria-disabled', 'true');
    expect(screen.getByRole('option', { name: 'Tắt' })).not.toHaveAttribute('aria-disabled', 'true');
  });

  it('tranh chấp version (409) tải lại và báo', async () => {
    const stub = stubFetch(settingsHandler(VIEW, () => errorResponse(409, 'conflict', 'Thiết lập đã được sửa.')));
    renderWithToaster(<ModelSettingsPanel devUser={MANAGER} />);

    fireEvent.change(await screen.findByRole('spinbutton', { name: /token đầu ra/ }), { target: { value: '100' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu cài đặt' }));

    expect(await screen.findByText(/vừa được người khác sửa/)).toBeInTheDocument();
    await waitFor(() => expect(stub.callsTo('/settings/model').filter((call) => call.method === 'GET'
      && !call.url.includes('revisions'))).toHaveLength(2));
  });

  it('menu hai nhóm (Spec 140 §4): Model theo quyền probe ở nhóm Tổ chức; /settings mở mục đầu tiên', async () => {
    // Có quyền Model: năm mục Cá nhân + Model ở nhóm Tổ chức.
    stubFetch((url, init) => url.endsWith('/api/v1/connectors')
      ? jsonResponse({ template_version: 1, items: [] })
      : url.endsWith('/api/v1/connectors/my')
        ? jsonResponse({ template_version: 1, subject: MANAGER, items: [] }) : settingsHandler(VIEW)(url, init));
    const { unmount } = render(
      <MemoryRouter initialEntries={['/settings/model']}>
        <Routes><Route path="/settings/*" element={<SettingsView devUser={MANAGER} />} /></Routes>
      </MemoryRouter>);
    const nav = screen.getByRole('navigation', { name: 'Mục cài đặt' });
    // Mục Model hiện sau khi probe quyền trả về (bất đồng bộ); mở thẳng URL lúc đang probe không bị đẩy đi.
    await waitFor(() => expect(within(nav).getAllByRole('link').map((link) => link.textContent))
      .toEqual(['Hồ sơ', 'Tùy chọn', 'Thông báo', 'Kết nối', 'Máy tính của agent', 'Chế độ duyệt', 'Giao diện chat',
        'Model']));
    expect(within(within(nav).getByRole('group', { name: 'Tổ chức' })).getAllByRole('link').map((link) => link.textContent))
      .toEqual(['Model']);
    expect(await screen.findByRole('spinbutton', { name: /token đầu ra/ })).toBeInTheDocument();
    fireEvent.click(within(nav).getByRole('link', { name: 'Kết nối' }));
    expect(await screen.findByRole('heading', { name: 'Tài khoản của bạn' })).toBeInTheDocument();
    unmount();

    // Không có quyền Model: không có nhóm Tổ chức; /settings mở Hồ sơ; URL Model chuyển về trang đầu.
    stubFetch((url) => url.endsWith('/api/v1/connectors')
      ? jsonResponse({ template_version: 1, items: [] })
      : url.endsWith('/api/v1/connectors/my')
        ? jsonResponse({ template_version: 1, subject: MANAGER, items: [] })
        : url.endsWith('/api/v1/settings/model/revisions')
          ? jsonResponse(HISTORY) : errorResponse(403, 'forbidden', 'Không có quyền'));
    render(
      <MemoryRouter initialEntries={['/settings/model']}>
        <Routes><Route path="/settings/*" element={<SettingsView devUser={MANAGER} />} /></Routes>
      </MemoryRouter>);
    await waitFor(() => expect(screen.getByRole('link', { name: 'Hồ sơ' })).toHaveAttribute('aria-current', 'page'));
    const navWithout = screen.getByRole('navigation', { name: 'Mục cài đặt' });
    expect(within(navWithout).getAllByRole('link').map((link) => link.textContent))
      .toEqual(['Hồ sơ', 'Tùy chọn', 'Thông báo', 'Kết nối', 'Máy tính của agent', 'Chế độ duyệt', 'Giao diện chat']);
    expect(within(navWithout).queryByRole('group', { name: 'Tổ chức' })).not.toBeInTheDocument();
    expect(screen.queryByRole('spinbutton')).not.toBeInTheDocument();
  });

  it('Sidebar: "Cài đặt" chỉ có trong menu tài khoản, và chỉ khi showSettings', () => {
    const props = {
      currentPage: 'workspace' as const, onSelectPage: vi.fn(), currentPersona: DEV_PERSONAS[MANAGER],
      onLogout: vi.fn(), pendingTaskCount: 0, agents: [], conversations: [], conversationsLoading: false,
      conversationsError: null, onReloadConversations: vi.fn(), onNewConversation: vi.fn(), onSelectConversation: vi.fn(),
      isMobileOpen: false, onCloseMobile: vi.fn(), onToggleSidebar: vi.fn(),
    };
    const { rerender } = render(<MemoryRouter><Sidebar {...props} /></MemoryRouter>);
    fireEvent.click(screen.getByRole('button', { name: /^Tài khoản:/ }));
    expect(screen.queryByRole('menuitem', { name: 'Cài đặt' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /^Tài khoản:/ }));
    rerender(<MemoryRouter><Sidebar {...props} showSettings /></MemoryRouter>);
    expect(screen.queryByRole('button', { name: 'Cài đặt' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /^Tài khoản:/ }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Cài đặt' }));
    expect(props.onSelectPage).toHaveBeenCalledWith('settings');
  });
});


describe('ChatAppearanceSettings', () => {
  afterEach(() => {
    setChatLayout('stream'); window.localStorage.removeItem(CHAT_LAYOUT_KEY);
    setChatStyle('minimal'); window.localStorage.removeItem(CHAT_STYLE_KEY);
  });

  it('Style hội thoại (Spec 099): mặc định Style 1; chọn Style 2 thì lưu trên trình duyệt, mỗi style có hình xem trước', () => {
    renderWithToaster(<ChatAppearanceSettings />);
    const group = screen.getByRole('radiogroup', { name: 'Style' });
    const minimal = within(group).getByRole('radio', { name: /Style 1/ });
    const bubble = within(group).getByRole('radio', { name: /Style 2/ });
    expect(minimal).toBeChecked();
    expect(screen.getByTestId('style-preview-minimal')).toHaveAttribute('data-chat-style', 'minimal');
    expect(screen.getByTestId('style-preview-bubble')).toHaveAttribute('data-chat-style', 'bubble');

    fireEvent.click(bubble);
    expect(bubble).toBeChecked();
    expect(window.localStorage.getItem(CHAT_STYLE_KEY)).toBe('bubble');
    // Style 2 đổi màu toàn app (sidebar, thẻ, nút) qua thuộc tính trên <html>.
    expect(document.documentElement).toHaveAttribute('data-app-style', 'bubble');
    fireEvent.click(minimal);
    expect(window.localStorage.getItem(CHAT_STYLE_KEY)).toBe('minimal');
    expect(document.documentElement).toHaveAttribute('data-app-style', 'minimal');
  });

  it('Style 3 · Mực: đổi màu toàn app qua data-app-style, hình xem trước mang màu Mực, chọn lại Style 1 thì về xám gốc', () => {
    renderWithToaster(<ChatAppearanceSettings />);
    const group = screen.getByRole('radiogroup', { name: 'Style' });
    const ink = within(group).getByRole('radio', { name: /Style 3/ });
    expect(screen.getByTestId('style-preview-ink')).toHaveAttribute('data-chat-style', 'ink');

    fireEvent.click(ink);
    expect(ink).toBeChecked();
    expect(window.localStorage.getItem(CHAT_STYLE_KEY)).toBe('ink');
    expect(document.documentElement).toHaveAttribute('data-app-style', 'ink');
    fireEvent.click(within(group).getByRole('radio', { name: /Style 1/ }));
    expect(document.documentElement).toHaveAttribute('data-app-style', 'minimal');
  });

  it('mặc định Slack cột giữa; chọn Slack sát trái / hai phía thì lưu trên trình duyệt, chọn lại cột giữa thì đổi lại', () => {
    renderWithToaster(<ChatAppearanceSettings />);
    const stream = screen.getByRole('radio', { name: /Slack – cột giữa/ });
    const wide = screen.getByRole('radio', { name: /Slack – sát trái/ });
    const split = screen.getByRole('radio', { name: /Hai phía/ });
    expect(stream).toBeChecked();
    expect(wide).not.toBeChecked();
    expect(split).not.toBeChecked();
    // Mỗi kiểu có hình xem trước riêng.
    expect(screen.getByTestId('layout-preview-stream')).toBeInTheDocument();
    expect(screen.getByTestId('layout-preview-wide')).toBeInTheDocument();
    expect(screen.getByTestId('layout-preview-split')).toBeInTheDocument();

    fireEvent.click(wide);
    expect(wide).toBeChecked();
    expect(window.localStorage.getItem(CHAT_LAYOUT_KEY)).toBe('wide');
    expect(within(screen.getByRole('region', { name: 'Thông báo trạng thái' })).getByText('Đã lưu.')).toBeInTheDocument();

    fireEvent.click(split);
    expect(split).toBeChecked();
    expect(window.localStorage.getItem(CHAT_LAYOUT_KEY)).toBe('split');

    fireEvent.click(stream);
    expect(stream).toBeChecked();
    expect(window.localStorage.getItem(CHAT_LAYOUT_KEY)).toBe('stream');
  });

  it('mục "Giao diện chat" nằm trong menu Cài đặt cho mọi người dùng và mở được trang chọn kiểu', async () => {
    stubFetch((url) => (url.includes('/settings/model') ? errorResponse(403, 'forbidden', 'Không đủ quyền') : undefined));
    render(
      <MemoryRouter initialEntries={['/settings/appearance']}>
        <Routes><Route path="/settings/*" element={<SettingsView devUser={MANAGER} />} /></Routes>
      </MemoryRouter>);
    expect(await screen.findByRole('radiogroup', { name: 'Giao diện chat' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Giao diện chat' })).toHaveAttribute('aria-current', 'page');
  });

});


describe('PreferencesSettings (Spec 140 D7)', () => {
  it('chọn English đổi ngôn ngữ ngay, rồi trả về Tiếng Việt', async () => {
    renderWithToaster(<PreferencesSettings />);
    try {
      fireEvent.click(screen.getByRole('radio', { name: 'English' }));
      expect(await screen.findByRole('radiogroup', { name: 'Language' })).toBeInTheDocument();
      expect(screen.getByRole('radio', { name: 'English' })).toBeChecked();
    } finally {
      fireEvent.click(screen.getByRole('radio', { name: 'Tiếng Việt' }));
    }
    expect(await screen.findByRole('radiogroup', { name: 'Ngôn ngữ' })).toBeInTheDocument();
  });

  it('chọn giao diện tối lưu trên trình duyệt', () => {
    renderWithToaster(<PreferencesSettings />);
    try {
      fireEvent.click(screen.getByRole('radio', { name: /^Tối/ }));
      expect(window.localStorage.getItem('cai-theme')).toBe('dark');
    } finally {
      fireEvent.click(screen.getByRole('radio', { name: /^Theo hệ thống/ }));
    }
  });
});
