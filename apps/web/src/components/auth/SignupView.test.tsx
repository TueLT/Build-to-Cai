import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { SignupView } from './SignupView';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

/** Màn tạo tổ chức (Spec 098 §2): `GET /auth/signup` theo cookie, `POST /auth/signup/orgs` rồi đi tới `next`. */

const INFO = { email: 'lan.nguyen@example.test', display_name: 'Lan Nguyễn', available: true };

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

function stubSignup(view: Response, create?: () => Response) {
  return stubFetch((url, init) => {
    if (url.endsWith('/api/v1/auth/signup') && (init?.method ?? 'GET') === 'GET') return view;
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
    expect(call.body).toEqual({ org_name: 'Trường Đông Đô', display_name: 'Lan Nguyễn' });
    expect(call.headers['X-Dev-User']).toBeUndefined();
    expect(call.headers['Idempotency-Key']).toBeTruthy();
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
