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

/**
 * Stub fetch bằng một handler nhận (url, init). Trả `undefined` từ handler nghĩa là route chưa được
 * mô tả trong test → trả 404 để lỗi hiện rõ thay vì im lặng.
 */
export function stubFetch(
  handler: (url: string, init?: RequestInit) => Response | undefined
): FetchStub {
  const calls: StubbedCall[] = [];
  const mock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push({
      url,
      method: init?.method ?? 'GET',
      headers: { ...((init?.headers as Record<string, string>) ?? {}) },
      body: typeof init?.body === 'string' ? JSON.parse(init.body) : null,
    });
    const response = handler(url, init);
    return Promise.resolve(
      response ?? errorResponse(404, 'not_found', `Test chưa mô tả route ${url}`)
    );
  });
  vi.stubGlobal('fetch', mock);
  return {
    mock,
    calls,
    callsTo: (fragment: string) => calls.filter((call) => call.url.includes(fragment)),
  };
}
