/** Thay lúc build (`define` của vite.config.ts): sha git của bản build và thời điểm build. */
declare const __CAI_BUILD_SHA__: string;
declare const __CAI_BUILD_TIME__: string;

/**
 * Thông tin phiên bản (Spec 140 §7; north-star ER-2): hiện ở trang Trợ giúp, gửi kèm góp ý, và "Chép thông tin" để người
 * dùng dán cho bộ phận hỗ trợ. Nhãn tiếng Anh cố định: người đọc là người hỗ trợ, không đổi theo ngôn ngữ giao diện.
 */
export const BUILD = { sha: __CAI_BUILD_SHA__, time: __CAI_BUILD_TIME__ };

export interface SupportContext {
  user: string;
  org: string;
  path: string;
  language: string;
}

/** Trình duyệt và hệ điều hành rút gọn từ user agent (đủ cho hỗ trợ; không gửi đi đâu ngoài góp ý). */
export function browserSummary(userAgent = typeof navigator === 'undefined' ? '' : navigator.userAgent): string {
  const browser = /Edg\/(\d+)/.exec(userAgent)?.[0].replace('Edg/', 'Edge ')
    ?? /Firefox\/(\d+)/.exec(userAgent)?.[0].replace('/', ' ')
    ?? /Chrome\/(\d+)/.exec(userAgent)?.[0].replace('/', ' ')
    ?? (/Version\/(\d+).*Safari/.exec(userAgent) ? `Safari ${/Version\/(\d+)/.exec(userAgent)?.[1]}` : null)
    ?? 'Unknown browser';
  const os = /Windows NT/.test(userAgent) ? 'Windows' : /iPhone|iPad/.test(userAgent) ? 'iOS'
    : /Android/.test(userAgent) ? 'Android' : /Mac OS X/.test(userAgent) ? 'macOS' : /Linux/.test(userAgent) ? 'Linux' : 'Unknown OS';
  return `${browser}, ${os}`;
}

export function supportInfo(context: SupportContext, now = new Date()): string {
  return [
    `cAI web: ${BUILD.sha} (built ${BUILD.time})`,
    `Page: ${context.path}`,
    `Organization: ${context.org}`,
    `User: ${context.user}`,
    `Browser: ${browserSummary()}`,
    `Language: ${context.language}`,
    `Time: ${now.toISOString()}`,
  ].join('\n');
}
