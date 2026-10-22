import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { SignupView } from './SignupView';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

/**
 * Màn tạo tổ chức (Spec 098 §2): `GET /auth/signup` theo cookie, `POST /auth/signup/orgs` rồi đi tới `next`. Chọn Template
 * khởi đầu (Spec 162 §3) khi có từ hai mục.
 */

const STARTER = {
  entry_id: 'starter', category: 'general', agents: 1, skills: 3,
  title: { vi: 'Khởi đầu với trợ lý quản trị', en: 'Start with an admin assistant' },
  summary: { vi: 'Một trợ lý giúp bạn dựng đội agent.', en: 'One assistant that helps you build your agent team.' },
};
const CONTENT = {
  entry_id: 'content_team', category: 'marketing', agents: 2, skills: 4,
  title: { vi: 'Đội nội dung', en: 'Content team' },
  summary: { vi: 'Viết bài và lịch đăng.', en: 'Writes posts and a posting plan.' },
};
const INFO = { email: 'lan.nguyen@example.test', display_name: 'Lan Nguyễn', available: true, templates: [STARTER] };

function LoginProbe() {
  const location = useLocation();
  return <p data-testid="login">{`${location.pathname}${location.search}`}</p>;
}

function renderSignup() {
  return render(
    <MemoryRouter initialEntries={['/signup']}>
      <Routes>
        <Route path="/signup" element={<SignupView />} />
        <Route path="/login" element={<LoginProbe />} />
      </Routes>
    </MemoryRouter>,
  );
}

function stubSignup(view: Response | (() => Response), create?: () => Response) {
  return stubFetch((url, init) => {
    if (url.endsWith('/api/v1/auth/signup') && (init?.method ?? 'GET') === 'GET') {
      return typeof view === 'function' ? view() : view;
    }
    if (url.endsWith('/api/v1/auth/signup/orgs') && init?.method === 'POST') return create?.();
    return undefined;
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('SignupView', () => {
  it('tạo tổ chức: gửi tên tổ chức + tên của bạn (điền sẵn từ Google), không gửi X-Dev-User, rồi đi tới next', async () => {
    const assign = vi.fn();
    vi.stubGlobal('location', { ...window.location, assign });
    const stub = stubSignup(jsonResponse(INFO), () => jsonResponse({ org_id: 'org-truong-dong-do', next: '/overview' }, 201));
    renderSignup();
    expect(await screen.findByTestId('signup-account')).toHaveTextContent('lan.nguyen@example.test');
    expect(screen.getByText(/chưa thuộc tổ chức nào/)).toBeInTheDocument();
    expect(screen.getByLabelText('Tên của bạn')).toHaveValue('Lan Nguyễn');

    fireEvent.click(screen.getByRole('button', { name: 'Tạo tổ chức' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Vui lòng nhập tên tổ chức');
    expect(stub.callsTo('/signup/orgs')).toHaveLength(0);

    fireEvent.change(screen.getByLabelText('Tên tổ chức'), { target: { value: '  Trường Đông Đô ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Tạo tổ chức' }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith('/overview'));
    const [call] = stub.callsTo('/signup/orgs');
    expect(call.body).toEqual({ org_name: 'Trường Đông Đô', display_name: 'Lan Nguyễn', template: 'starter' });
    expect(screen.queryByTestId('signup-templates')).not.toBeInTheDocument();  // một mục: không hỏi
    expect(call.headers['X-Dev-User']).toBeUndefined();
    expect(call.headers['Idempotency-Key']).toBeTruthy();
  });

  it('chọn Template khởi đầu: mục đầu mặc định, gửi mục đã chọn; mục bị gỡ → tải lại và báo chọn lại', async () => {
    const assign = vi.fn();
    vi.stubGlobal('location', { ...window.location, assign });
    let creates = 0;
    const stub = stubSignup(
      () => jsonResponse({ ...INFO, templates: [STARTER, CONTENT] }),
      () => (++creates === 1
        ? errorResponse(422, 'template_not_available', 'Đã gỡ')
        : jsonResponse({ org_id: 'org-noi-dung', next: '/overview' }, 201)),
    );
    renderSignup();
    const group = await screen.findByRole('radiogroup', { name: 'Bắt đầu với' });
    expect(group).toHaveTextContent('1 agent · 3 kỹ năng');
    expect(screen.getByRole('radio', { name: /Khởi đầu với trợ lý quản trị/ })).toBeChecked();
    fireEvent.click(screen.getByRole('radio', { name: /Đội nội dung/ }));
    fireEvent.change(screen.getByLabelText('Tên tổ chức'), { target: { value: 'Tiệm Nội Dung' } });
    fireEvent.click(screen.getByRole('button', { name: 'Tạo tổ chức' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('vừa được gỡ khỏi danh mục');
    expect(stub.callsTo('/signup/orgs')[0].body).toMatchObject({ template: 'content_team' });
    await waitFor(() => expect(stub.calls.filter((call) => call.url.endsWith('/auth/signup'))).toHaveLength(2));
    expect(screen.getByLabelText('Tên tổ chức')).toHaveValue('Tiệm Nội Dung');
    fireEvent.click(screen.getByRole('button', { name: 'Tạo tổ chức' }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith('/overview'));
  });

  it('hết suất hôm nay (GET hoặc 429 lúc gửi): form khóa, báo thử lại ngày mai', async () => {
    stubSignup(jsonResponse({ ...INFO, available: false }));
    const { unmount } = renderSignup();
    expect(await screen.findByTestId('signup-full')).toHaveTextContent('thử lại vào ngày mai');
    expect(screen.getByRole('button', { name: 'Tạo tổ chức' })).toBeDisabled();
    expect(screen.getByLabelText('Tên tổ chức')).toBeDisabled();
    unmount();

    stubSignup(jsonResponse(INFO), () => errorResponse(429, 'signup_limit_reached', 'Hôm nay đã đủ'));
    renderSignup();
    fireEvent.change(await screen.findByLabelText('Tên tổ chức'), { target: { value: 'Tổ chức muộn' } });
    fireEvent.click(screen.getByRole('button', { name: 'Tạo tổ chức' }));
    expect(await screen.findByTestId('signup-full')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Tạo tổ chức' })).toBeDisabled();
  });

  it('mạng này đã tạo đủ tổ chức hôm nay (429 signup_rate_limited, Spec 112 §7): khóa form, nói đúng lý do', async () => {
    stubSignup(jsonResponse(INFO), () => errorResponse(429, 'signup_rate_limited', 'Mạng này đã đủ'));
    renderSignup();
    fireEvent.change(await screen.findByLabelText('Tên tổ chức'), { target: { value: 'Tổ chức C' } });
    fireEvent.click(screen.getByRole('button', { name: 'Tạo tổ chức' }));
    expect(await screen.findByTestId('signup-full')).toHaveTextContent('Mạng bạn đang dùng đã tạo đủ tổ chức mới hôm nay');
    expect(screen.getByRole('button', { name: 'Tạo tổ chức' })).toBeDisabled();
  });

  it('email đã thuộc tổ chức khác: báo đăng nhập lại', async () => {
    stubSignup(jsonResponse(INFO), () => errorResponse(409, 'google_email_taken', 'Đã thuộc một tổ chức'));
    renderSignup();
    fireEvent.change(await screen.findByLabelText('Tên tổ chức'), { target: { value: 'Tổ chức B' } });
    fireEvent.click(screen.getByRole('button', { name: 'Tạo tổ chức' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('đã thuộc một tổ chức');
  });

  it('cookie hết hạn (401) → /login?error=signup_expired; tự đăng ký tắt (404) → google_not_linked', async () => {
    stubSignup(errorResponse(401, 'signup_ticket_invalid', 'Hết hạn'));
    const { unmount } = renderSignup();
    expect(await screen.findByTestId('login')).toHaveTextContent('/login?error=signup_expired');
    unmount();

    stubSignup(errorResponse(404, 'signup_disabled', 'Tắt'));
    renderSignup();
    expect(await screen.findByTestId('login')).toHaveTextContent('/login?error=google_not_linked');
  });
});
