import { afterEach, describe, expect, it, vi } from 'vitest';
import i18n from '../i18n';
import { ApiError, describeApiError, formatWait, revokeMyOtherSessions } from './client';
import { stubFetch } from '../test/apiStub';

/** Spec 112 §7: lỗi 429 nói rõ bao lâu nữa thử lại được (header `Retry-After`), cả vi và en. */

function tooMany(code: string, retryAfter?: number): Response {
  return new Response(JSON.stringify({ code, message: 'x', correlation_id: 'corr-test', retryable: true }), {
    status: 429,
    headers: { 'content-type': 'application/json', ...(retryAfter ? { 'Retry-After': String(retryAfter) } : {}) },
  });
}

afterEach(async () => {
  vi.unstubAllGlobals();
  await i18n.changeLanguage('vi');
});

describe('lỗi giới hạn tần suất', () => {
  it('đọc Retry-After của response 429 vào ApiError', async () => {
    stubFetch(() => tooMany('org_request_limit_reached', 754));
    const failure = await revokeMyOtherSessions({ devUser: 'user-a' }).catch((cause: unknown) => cause);
    expect(failure).toBeInstanceOf(ApiError);
    expect((failure as ApiError).retryAfter).toBe(754);
    expect((failure as ApiError).retryable).toBe(true);
    expect(describeApiError(failure as ApiError)).toBe(
      'Tổ chức của bạn đã giao đủ số việc cho phép trong một giờ. Thử lại sau 13 phút.');
  });

  it('không có Retry-After: câu chung, không có con số', async () => {
    stubFetch(() => tooMany('rate_limited'));
    const failure = await revokeMyOtherSessions({ devUser: 'user-a' }).catch((cause: unknown) => cause) as ApiError;
    expect(failure.retryAfter).toBeNull();
    expect(describeApiError(failure)).toBe('Bạn đang thao tác quá nhanh. Đợi một chút rồi thử lại.');
  });

  it('thời gian chờ làm tròn lên theo đơn vị và theo ngôn ngữ', async () => {
    expect(formatWait(45, 'vi')).toBe('45 giây');
    expect(formatWait(61, 'vi')).toBe('2 phút');
    expect(formatWait(3600, 'en')).toBe('1 hour');
    await i18n.changeLanguage('en');
    const failure = new ApiError(429, { code: 'rate_limited', message: 'x', retryable: true }, 30);
    expect(describeApiError(failure)).toBe('You are doing that too quickly. Try again in 30 seconds.');
    expect(describeApiError(new ApiError(429, { code: 'signup_rate_limited', message: 'x' }))).toBe(
      'Your network has already created the maximum number of new organizations today. Please try again tomorrow.');
  });
});
