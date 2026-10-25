import { pickOrg } from '../auth/orgSelection';
import { loadSession } from '../auth/session';
import { getAuthMe, getMemberships, setSessionAuth, type AuthMeView } from './client';
import { holdUntilShown, prefetchConversation } from './useConversation';

type Memberships = Awaited<ReturnType<typeof getMemberships>>;

/** Slug sau "/conversations/": id thật hoặc "new". */
export function conversationSlug(pathname: string): string | null {
  return pathname.startsWith('/conversations/')
    ? decodeURIComponent(pathname.slice('/conversations/'.length).split('/')[0] ?? '')
    : null;
}

/* Lúc tải trang (Spec 140 D16): hỏi phiên (`/auth/me`), org (`/auth/memberships`) và, khi mở thẳng một hội thoại, nội dung
   hội thoại ngay khi bundle chạy, không chờ lượt vẽ đầu của React rồi tới effect của `App` (máy chậm: mỗi bước vài trăm ms,
   nối tiếp nhau). `App` lấy lại mỗi kết quả đúng một lần; người khác (đăng nhập, đổi người) thì `App` tự hỏi như cũ. */
let auth: Promise<AuthMeView> | null = null;
let memberships: { principal: string; page: Promise<Memberships> } | null = null;

export function startBoot(pathname: string): void {
  auth = getAuthMe();
  auth.then((me) => {
    // Như `App`: phiên Google (cookie) thắng người mẫu.
    const google = me.auth_method === 'google' && me.principal_id ? me.principal_id : null;
    setSessionAuth(google ? 'google' : 'dev');
    const principal = google ?? loadSession();
    if (!principal) return;
    const page = getMemberships(principal);
    memberships = { principal, page };
    const opened = conversationSlug(pathname);
    page.then(({ items }) => {
      if (!opened || opened === 'new') return;
      const { org, root, saved } = pickOrg(principal, items);
      // Org nhớ trong phiên đã không còn: `App` về trang chủ, không mở hội thoại này.
      if (saved && org !== saved) return;
      holdUntilShown(prefetchConversation(opened, principal, 0, org !== root ? org : null));
    }).catch(() => {});
  }).catch(() => {});
}

/** Kết quả `/auth/me` lúc tải trang, một lần. */
export function takeBootAuth(): Promise<AuthMeView> | null {
  const pending = auth;
  auth = null;
  return pending;
}

/** Kết quả `/auth/memberships` lúc tải trang của đúng người này, một lần. */
export function takeBootMemberships(principal: string): Promise<Memberships> | null {
  const pending = memberships?.principal === principal ? memberships.page : null;
  memberships = null;
  return pending;
}
