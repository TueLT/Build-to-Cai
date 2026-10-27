import { vi } from 'vitest';

/** Tiện ích stub `fetch` theo URL cho test: không gọi API thật, không dùng dữ liệu giả ngoài test. */

export interface StubbedCall {
  url: string;
  method: string;
  headers: Record<string, string>;
  body: unknown;
}

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

export function errorResponse(status: number, code: string, message: string): Response {
  return jsonResponse({ code, message, correlation_id: 'corr-test', retryable: status === 503 }, status);
}

export const HEALTH_OK = { status: 'ok', service: 'cai-api' };

export interface FetchStub {
  mock: ReturnType<typeof vi.fn>;
  calls: StubbedCall[];
  callsTo: (fragment: string) => StubbedCall[];
}

type Handler = (url: string, init?: RequestInit) => Response | undefined;

/** Route mà mỗi cờ của `GET /me/access` đại diện (Spec 140 PR 8b); cờ true khi một route của nó trả 2xx. `admin` là
 *  `admin.view`: dashboard, cấu hình role và chi phí cùng quyền. */
const ACCESS_ROUTES: Record<string, string[]> = {
  admin: ['/admin/overview', '/admin/roles', '/settings/usage'], model_settings: ['/settings/model'],
  provider_keys: ['/settings/provider-keys'], connectors_admin: ['/connectors'], data_export: ['/org/exports'],
  org_settings: ['/settings/organization'],
};

/**
 * `GET /me/access` mà test không tự mô tả: suy cờ từ cách test mô tả các route cũ (trước PR 8b app gọi thử từng route
 * và xem 403), để test viết theo route cũ vẫn đúng. Gọi handler không ghi vào `calls`. Tickets: 2xx và gửi hoặc xử lý được.
 */
async function derivedAccess(handler: Handler, url: string): Promise<Response> {
  const base = url.slice(0, url.indexOf('/me/access'));
  const ok = (path: string) => handler(`${base}${path}`, { method: 'GET' })?.ok === true;
  const flags: Record<string, boolean> = Object.fromEntries(
    Object.entries(ACCESS_ROUTES).map(([flag, paths]) => [flag, paths.some(ok)]));
  const tickets = handler(`${base}/tickets`, { method: 'GET' });
  const list = tickets?.ok ? await tickets.json() as { can_create?: boolean; can_manage?: boolean } : null;
  flags.tickets = Boolean(list && (list.can_create || list.can_manage));
  return jsonResponse(flags);
}

/**
 * Stub fetch bằng một handler nhận (url, init). Trả `undefined` từ handler nghĩa là route chưa được
 * mô tả trong test → trả 404 để lỗi hiện rõ thay vì im lặng (trừ `/me/access`, suy từ các route cũ).
 */
export function stubFetch(handler: Handler): FetchStub {
  const calls: StubbedCall[] = [];
  const mock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push({
      url,
      method: init?.method ?? 'GET',
      headers: { ...((init?.headers as Record<string, string>) ?? {}) },
      body: typeof init?.body === 'string' ? JSON.parse(init.body) : null,
    });
    const response = handler(url, init);
    if (response === undefined && /\/me\/access(\?|$)/.test(url)) return derivedAccess(handler, url);
    return response ?? errorResponse(404, 'not_found', `Test chưa mô tả route ${url}`);
  });
  vi.stubGlobal('fetch', mock);
  return {
    mock,
    calls,
    callsTo: (fragment: string) => calls.filter((call) => call.url.includes(fragment)),
  };
}
