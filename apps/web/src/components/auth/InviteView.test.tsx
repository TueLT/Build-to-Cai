import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { InviteView } from './InviteView';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

/**
 * Trang nhận lời mời (Spec 114): token ở phần `#` của link, gửi trong thân JSON (không bao giờ trong URL), cất vào
 * sessionStorage cho vòng đăng nhập Google; nhận lời mời rồi đi tới `next`.
 */

const TOKEN = 'tok_0123456789abcdefghijklmnopqrstuvwxyzABCD';
const PREVIEW = {
  org_name: 'Công ty Mẫu', inviter_name: 'Lan Quản Trị', roles: [], space_name: 'Nhóm nội dung',
  space_roles: ['Biên tập viên'], email_hint: null, expires_at: '2026-10-29T05:00:00Z', google_email: null,
  email_matches: null,
};

function stubInvite(preview: () => Response, accept?: () => Response) {
  return stubFetch((url, init) => {
    if (url.endsWith('/api/v1/auth/signup/invites/preview') && init?.method === 'POST') return preview();
    if (url.endsWith('/api/v1/auth/signup/invites/accept') && init?.method === 'POST') return accept?.();
    return undefined;
  });
}

function openAt(path: string) {
  window.history.replaceState(null, '', path);
}

beforeEach(() => {
  window.sessionStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  openAt('/');
});

describe('InviteView', () => {
  it('đọc token từ phần # rồi bỏ nó khỏi thanh địa chỉ, gửi token trong thân JSON, mời đăng nhập Google', async () => {
    openAt(`/invite#${TOKEN}`);
    const stub = stubInvite(() => jsonResponse(PREVIEW));
    render(<InviteView />);
    expect(await screen.findByTestId('invite-summary')).toHaveTextContent(
      'Lan Quản Trị mời bạn tham gia Nhóm nội dung của Công ty Mẫu trên cAI.');
    expect(screen.getByText('Vai trò: Biên tập viên')).toBeInTheDocument();
    expect(window.location.hash).toBe('');
    expect(window.sessionStorage.getItem('cai.invite.token')).toBe(TOKEN);
    const [call] = stub.callsTo('/invites/preview');
    expect(call.body).toEqual({ token: TOKEN });
    expect(call.url).not.toContain(TOKEN);
    expect(screen.getByRole('link', { name: 'Tiếp tục với Google' })).toHaveAttribute(
      'href', '/api/v1/auth/google/start?next=%2Finvite');
  });

  it('sau đăng nhập Google (token từ sessionStorage): nhận lời mời rồi đi tới next', async () => {
    window.sessionStorage.setItem('cai.invite.token', TOKEN);
    openAt('/invite');
    const assign = vi.fn();
    vi.stubGlobal('location', { ...window.location, hash: '', search: '', pathname: '/invite', assign });
    const stub = stubInvite(() => jsonResponse({ ...PREVIEW, google_email: 'moi@example.test' }),
      () => jsonResponse({ org_id: 'org-mau', member_id: 'user-moi', next: '/' }));
    render(<InviteView />);
    expect(await screen.findByTestId('invite-account')).toHaveTextContent('moi@example.test');
    fireEvent.click(screen.getByRole('button', { name: 'Nhận lời mời' }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith('/'));
    expect(stub.callsTo('/invites/accept')[0].body).toEqual({ token: TOKEN });
    expect(stub.callsTo('/invites/accept')[0].headers['X-Dev-User']).toBeUndefined();
    expect(window.sessionStorage.getItem('cai.invite.token')).toBeNull();
  });

  it('lời mời qua email mà tài khoản khác email: báo và cho chọn tài khoản khác, không có nút nhận', async () => {
    window.sessionStorage.setItem('cai.invite.token', TOKEN);
    openAt('/invite');
    stubInvite(() => jsonResponse({ ...PREVIEW, email_hint: 'an***@example.test', google_email: 'khac@example.test',
      email_matches: false }));
    render(<InviteView />);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Lời mời này dành cho an***@example.test. Đăng nhập Google bằng đúng tài khoản đó.');
    expect(screen.queryByRole('button', { name: 'Nhận lời mời' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Dùng tài khoản Google khác' })).toBeInTheDocument();
  });

  it('lời mời đã dùng/thu hồi/hết hạn, hoặc link không có token: báo không còn dùng được', async () => {
    openAt(`/invite#${TOKEN}`);
    stubInvite(() => errorResponse(404, 'invite_invalid', 'Lời mời không còn dùng được.'));
    const { unmount } = render(<InviteView />);
    expect(await screen.findByTestId('invite-invalid')).toBeInTheDocument();
    expect(window.sessionStorage.getItem('cai.invite.token')).toBeNull();
    unmount();
    openAt('/invite');
    render(<InviteView />);
    expect(screen.getByTestId('invite-invalid')).toBeInTheDocument();
  });

  it('tài khoản đã thuộc một tổ chức (?account=member): báo, mở cAI hoặc chọn tài khoản khác', async () => {
    window.sessionStorage.setItem('cai.invite.token', TOKEN);
    openAt('/invite?account=member');
    stubInvite(() => jsonResponse(PREVIEW));
    render(<InviteView />);
    expect(await screen.findByTestId('invite-member')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Mở cAI' })).toHaveAttribute('href', '/');
  });
});
