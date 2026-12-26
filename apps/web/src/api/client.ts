/**
 * Client REST mỏng cho `/api/v1`.
 *
 * - Type lấy từ `schema.d.ts` sinh bằng `npm run gen:types` (nguồn: contracts/openapi.json).
 *   Không viết lại schema ở FE, không sửa tay file sinh. Bản `openapi-typescript` được pin chính xác
 *   ở 6.7.6: nhánh 7.x khai peer `typescript@^5.x` trong khi repo đã pin `typescript@7.0.2` nên
 *   `npm ci` sẽ fail; đổi lên 7.x khi peer range hỗ trợ TypeScript 7.
 * - Mọi mutation tự gắn `Idempotency-Key` (UUID mới mỗi lần gọi) theo Spec 004 §1.
 * - Danh tính: phiên Google (Spec 057) đi bằng cookie httpOnly `cai_session` cùng origin (qua proxy Vite) — client
 *   KHÔNG gửi `X-Dev-User`; người mẫu (local/test/demo) đi qua header `X-Dev-User`. Caller vẫn truyền `devUser`
 *   (= principal id của người đang dùng, cả hai cách) để cache/so người duyệt không đổi; client tự quyết có gắn
 *   header hay không theo cách đăng nhập (`setSessionAuth`, `App` đặt sau `GET /auth/me`).
 * - Lỗi luôn được parse về `ErrorBody` (code, message, correlation_id, retryable) và ném ra
 *   `ApiError` có phân biệt 401/403/404/409/503.
 */

import type { components } from './schema';
import { runtimeConfig } from './runtimeConfig';
import i18n from '../i18n';
import { uiLocale } from '../lib/locale';

type Schemas = components['schemas'];

export type ErrorBody = Schemas['ErrorBody'];
export type TaskView = Schemas['TaskView'];
export type TaskPage = Schemas['TaskPage'];
export type TaskStatus = Schemas['TaskStatus'];
export type ConversationView = Schemas['ConversationView'];
export type ConversationPage = Schemas['ConversationPage'];
export type SearchResults = Schemas['SearchResults'];
export type MessageSearchHit = Schemas['MessageSearchHit'];
export type FileSearchHit = Schemas['FileSearchHit'];
/**
 * Tin/request của một việc tiếp nối (nhắn tiếp trong luồng của việc đã xong): `follow_up_assignment_id` = assignment gốc
 * (`thread_id` của luồng) trên MỌI tin của request tiếp nối và trên request. Backend đã có field; `schema.d.ts` sinh lại
 * khi merge — tới lúc đó khai cục bộ ở đây (không sửa file sinh).
 */
export type FollowUpLink = { follow_up_assignment_id?: string | null };
export type Message = Schemas['Message'] & FollowUpLink;
export type MessagePage = Schemas['MessagePage'];
/**
 * Receipt của `POST /conversations/{id}/messages`. Phòng "@-only" (phản hồi vòng 2, mục A — backend đang thêm, chưa có
 * trong `schema.d.ts`): `status = "posted"` khi tin chỉ được lưu, không thành việc (không @ agent nào) — `request_id`
 * rỗng; nhắc nhiều agent → mỗi agent một request (`request_ids`). Kiểu cục bộ cho tới khi sinh lại từ contract.
 */
export type AcceptedRequest = Omit<Schemas['AcceptedRequest'], 'request_id' | 'status'> & {
  request_id: string | null;
  request_ids?: string[];
  status: 'queued' | 'posted';
};
export type RequestView = Schemas['RequestView'] & FollowUpLink;
export type RequestPage = Schemas['RequestPage'];
export type RunView = Schemas['RunView'];
export type RunStatus = Schemas['RunStatus'];
export type WaitReason = Schemas['WaitReason'];
export type ApprovalView = Schemas['ApprovalView'];
export type ProposalStatus = Schemas['ProposalStatus'];
export type DecisionChoice = Schemas['DecisionChoice'];
export type DecisionCommand = Schemas['DecisionCommand'];
export type DecisionReceipt = Schemas['DecisionReceipt'];
export type EffectView = Schemas['EffectView'];
export type EffectStatus = Schemas['EffectStatus'];
export type EffectPayload = Schemas['EffectPayload'];
export type Observation = Schemas['Observation'];
export type Hypothesis = Schemas['Hypothesis'];
export type NotificationView = Schemas['NotificationView'];
export type NotificationPage = Schemas['NotificationPage'];
export type NotificationUnreadCount = Schemas['NotificationUnreadCount'];
export type NotificationReadAllResult = Schemas['NotificationReadAllResult'];

export const API_V1_PREFIX = '/api/v1';
export const DEV_USER_HEADER = 'X-Dev-User';
/** Org đang làm việc (Spec 087 §7): người ở nhiều org (org gốc và space) chọn org cho mọi request; thiếu = org gốc. */
export const ORG_HEADER = 'X-CAI-Org';
export const IDEMPOTENCY_KEY_HEADER = 'Idempotency-Key';

/**
 * Cách đăng nhập hiện hành (Spec 057 §7): `google` = phiên cookie do cAI cấp, không gửi `X-Dev-User` (backend: cookie
 * thắng header); `dev` = người mẫu, gửi `X-Dev-User`. `App` đặt sau `GET /auth/me` và khi đăng xuất; mặc định `dev` để
 * test và màn lẻ giữ hành vi cũ.
 */
export type AuthMethod = 'google' | 'dev';
let currentAuthMethod: AuthMethod = 'dev';
export function setSessionAuth(method: AuthMethod): void {
  currentAuthMethod = method;
}
/** Org đang chọn ở bộ chuyển org; null = org gốc của người dùng (không gửi `X-CAI-Org`). `App` đặt trước khi dựng workspace. */
let currentOrg: string | null = null;
export function setCurrentOrg(org: string | null): void {
  currentOrg = org;
}
export function currentOrgId(): string | null {
  return currentOrg;
}
/** Header danh tính cho mọi request (fetch, XHR, SSE): `X-Dev-User` (người mẫu) và `X-CAI-Org` (org đang chọn, hay `org`
 * của riêng request đó, nếu có). */
export function identityHeaders(devUser: string | undefined, org: string | null = currentOrg): Record<string, string> {
  const headers: Record<string, string> = currentAuthMethod === 'google' || !devUser ? {} : { [DEV_USER_HEADER]: devUser };
  if (org) headers[ORG_HEADER] = org;
  return headers;
}

/** FE polling tạm; cấu hình công khai tại runtimeConfig, chờ task nối SSE. */
export const POLL_INTERVAL_MS = runtimeConfig.pollIntervalMs;
export const POLL_MAX_ATTEMPTS = runtimeConfig.pollMaxAttempts;

export type ApiErrorKind =
  | 'network'
  | 'unauthenticated'
  | 'forbidden'
  | 'not_found'
  | 'conflict'
  | 'validation'
  | 'not_implemented'
  | 'unavailable'
  | 'unknown';

function kindForStatus(status: number): ApiErrorKind {
  switch (status) {
    case 0:
      return 'network';
    case 401:
      return 'unauthenticated';
    case 403:
      return 'forbidden';
    case 404:
      return 'not_found';
    case 409:
      return 'conflict';
    case 422:
      return 'validation';
    case 501:
      return 'not_implemented';
    case 503:
      return 'unavailable';
    default:
      return 'unknown';
  }
}

/** Lỗi API đã phân loại; giữ nguyên `correlation_id` để đối chiếu log backend. */
export class ApiError extends Error {
  readonly status: number;
  readonly kind: ApiErrorKind;
  readonly code: string;
  readonly correlationId: string | null;
  readonly retryable: boolean;
  /** Field thêm của body lỗi ngoài `ErrorBody` (vd. `current` của 409 workspace, Spec 068 §4); không có thì rỗng. */
  readonly details: Record<string, unknown>;
  /** Giây nên chờ trước khi thử lại (header `Retry-After` của 429, Spec 112 §7); không có thì null. */
  readonly retryAfter: number | null;

  constructor(status: number, body: Partial<ErrorBody> & { message: string } & Record<string, unknown>,
    retryAfter: number | null = null) {
    super(body.message);
    this.name = 'ApiError';
    this.status = status;
    this.kind = kindForStatus(status);
    this.code = body.code ?? 'unknown';
    this.correlationId = body.correlation_id ?? null;
    this.retryable = body.retryable ?? false;
    this.retryAfter = retryAfter;
    const { code: _code, message: _message, correlation_id: _correlation, retryable: _retryable, ...details } = body;
    this.details = details;
  }
}

export function isApiError(value: unknown): value is ApiError {
  return value instanceof ApiError;
}

/** Lỗi bất kỳ (lỗi mạng, lỗi lập trình…) thành `ApiError` để UI hiện cùng một kiểu banner; đã là `ApiError` thì giữ nguyên. */
export function asApiError(cause: unknown): ApiError {
  return cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });
}

/** Nhãn lỗi theo ngôn ngữ đang chọn (i18n `apiError.*`); ưu tiên `code` có nghĩa riêng, còn lại theo status. */
const CODE_MESSAGES = new Set([
  'template_not_configured', 'no_target_agent',
  // Spec 057 §5: lỗi của luồng đặt họp (phiếu duyệt có thông báo i18n riêng, đây là bản dự phòng cho banner chung).
  'attendee_not_in_org', 'not_organizer', 'user_account_not_connected',
  // Spec 112: CSRF, phiên đăng nhập, giới hạn tần suất.
  'csrf_rejected', 'session_not_found', 'no_current_session', 'signup_rate_limited',
  // Spec 122 §4: tổ chức đã dùng hết hạn mức tháng (402).
  'usage_cap_reached',
  // Spec 113: dữ liệu của cả tổ chức chỉ thao tác ở org gốc.
  'root_org_only',
  // Spec 131 §5: trang chọn file của connector.
  'connector_picker_not_configured', 'connector_account_not_connected',
  // Spec 175 §5: chế độ tài khoản của connector.
  'account_mode_unsupported', 'account_mode_root_only',
]);
/** Spec 112 §7: lỗi 429 nói rõ bao lâu nữa thử lại được (theo `Retry-After`). */
const WAIT_MESSAGES = new Set(['rate_limited', 'org_request_limit_reached']);

/** Thời gian chờ theo ngôn ngữ đang chọn, làm tròn lên đơn vị gần nhất ("45 giây", "12 phút", "1 giờ"). */
export function formatWait(seconds: number, language: string = i18n.language): string {
  const [unit, size] = seconds < 60 ? ['second', 1] as const : seconds < 3600 ? ['minute', 60] as const : ['hour', 3600] as const;
  return new Intl.NumberFormat(uiLocale(language), { style: 'unit', unit, unitDisplay: 'long' })
    .format(Math.max(1, Math.ceil(seconds / size)));
}

export function describeApiError(error: ApiError): string {
  if (WAIT_MESSAGES.has(error.code)) {
    return error.retryAfter
      ? i18n.t(`apiError.${error.code}`, { wait: formatWait(error.retryAfter) })
      : i18n.t(`apiError.${error.code}Soon`);
  }
  if (CODE_MESSAGES.has(error.code)) return i18n.t(`apiError.${error.code}`);
  switch (error.kind) {
    case 'unauthenticated':
      return i18n.t(currentAuthMethod === 'google' ? 'apiError.unauthenticatedGoogle' : 'apiError.unauthenticatedDev');
    case 'network':
    case 'forbidden':
    case 'not_found':
    case 'conflict':
    case 'validation':
    case 'not_implemented':
    case 'unavailable':
      return i18n.t(`apiError.${error.kind}`);
    default:
      // Lỗi máy chủ (5xx) không có mã riêng: câu cho người dùng thay vì "Internal Server Error"/"code unknown".
      if (error.status >= 500) return i18n.t('apiError.server');
      return error.message || i18n.t('apiError.unknown');
  }
}

function newIdempotencyKey(): string {
  const webCrypto = globalThis.crypto;
  if (webCrypto && typeof webCrypto.randomUUID === 'function') {
    return webCrypto.randomUUID();
  }
  // Fallback cho môi trường không có Web Crypto; chỉ dùng để dedupe request, không dùng cho bảo mật.
  return `idem-${Date.now().toString(16)}-${Math.random().toString(16).slice(2)}`;
}

export interface CallOptions {
  /** Principal id của người đang dùng; chỉ thành header X-Dev-User khi đăng nhập bằng người mẫu (`identityHeaders`). */
  devUser: string;
  signal?: AbortSignal;
  /** GET cần để vẽ hội thoại (nội dung, danh sách hội thoại, danh bạ): không chờ `holdOtherReads`. */
  first?: boolean;
  /** Org của riêng request này (`null`: org gốc); không có thì theo org đang chọn (`setCurrentOrg`). Dùng khi đọc trước
   * lúc tải trang, trước khi `App` chọn org (`api/boot.ts`). */
  org?: string | null;
}

/* Mở thẳng một hội thoại (F5, deep link): nội dung hội thoại đọc trước, các GET khác lúc vào app (thanh bên, thông báo,
   quyền…) chờ lượt đọc đó xong, tối đa HOLD_MAX_MS. Trình duyệt chỉ mở 6 kết nối HTTP/1.1 tới một máy chủ (SSE giữ một)
   và máy chủ xử lý gần như lần lượt, nên mười mấy GET lúc vào app đẩy nội dung hội thoại ra sau ~0,5 s (Spec 140 D16). */
const HOLD_MAX_MS = 2_500;
let held: Promise<void> | null = null;
let heldUntil: Promise<unknown> | null = null;

export function holdOtherReads(until: Promise<unknown>): void {
  // Cùng một lượt đọc (đọc trước lúc tải trang rồi `App` gọi lại khi chọn org): giữ hạn chờ đã tính từ lần đầu.
  if (held && heldUntil === until) return;
  heldUntil = until;
  const gate: Promise<void> = Promise.race([
    until.then(() => undefined, () => undefined),
    new Promise<void>((resolve) => { setTimeout(resolve, HOLD_MAX_MS); }),
  ]).then(() => { if (held === gate) held = null; });
  held = gate;
}

interface RequestOptions extends CallOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  headers?: Record<string, string>;
  body?: unknown;
  query?: Record<string, string | number | undefined>;
  /** Request vẫn đi khi trang đang đóng/ẩn (báo hết hiện diện, Spec 168 §2). */
  keepalive?: boolean;
}

function buildUrl(path: string, query?: RequestOptions['query']): string {
  const url = `${API_V1_PREFIX}${path}`;
  if (!query) return url;
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined) search.set(key, String(value));
  }
  const qs = search.toString();
  return qs ? `${url}?${qs}` : url;
}

async function errorFromResponse(response: Response): Promise<ApiError> {
  let body: Partial<ErrorBody> & Record<string, unknown> = {};
  try {
    const parsed: unknown = await response.json();
    if (parsed && typeof parsed === 'object') body = parsed as Partial<ErrorBody> & Record<string, unknown>;
  } catch {
    // Response không phải JSON (ví dụ proxy trả HTML): giữ message mặc định bên dưới.
  }
  const retryAfter = Number.parseInt(response.headers.get('Retry-After') ?? '', 10);
  return new ApiError(response.status, {
    ...body,
    message: typeof body.message === 'string' && body.message ? body.message : `HTTP ${response.status}`,
  }, Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : null);
}

async function request<T>(path: string, options: RequestOptions): Promise<T> {
  const method = options.method ?? 'GET';
  const headers: Record<string, string> = {
    Accept: 'application/json',
    ...identityHeaders(options.devUser, options.org),
    ...options.headers,
  };
  if (method !== 'GET') {
    headers['Content-Type'] = 'application/json';
    // Mọi mutation đều phải có Idempotency-Key (Spec 004 §1); thiếu header là 422.
    headers[IDEMPOTENCY_KEY_HEADER] = newIdempotencyKey();
  }

  if (held && method === 'GET' && !options.first) await held;
  let response: Response;
  try {
    response = await fetch(buildUrl(path, options.query), {
      method,
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
      keepalive: options.keepalive,
    });
  } catch (error) {
    // Hủy request là hành vi bình thường của React effect, không phải lỗi API.
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    throw new ApiError(0, {
      code: 'network_error',
      message: error instanceof Error ? error.message : 'Không gọi được API.',
      retryable: true,
    });
  }

  if (!response.ok) throw await errorFromResponse(response);
  if (response.status === 204) return undefined as T;

  try {
    return (await response.json()) as T;
  } catch {
    throw new ApiError(response.status, {
      code: 'invalid_response',
      message: 'Response không phải JSON hợp lệ.',
    });
  }
}

/** Giữ hành vi danh sách hiện tại khi BE đã giới hạn từng trang.
 * UI phân trang riêng có thể gọi request từng page trong task tiếp theo.
 */
async function listAllPages<T>(
  path: string,
  options: CallOptions,
  filters: Record<string, string | undefined> = {}
): Promise<{ items: T[]; next_cursor: null }> {
  const items: T[] = [];
  const visited = new Set<string>();
  let cursor: string | undefined;
  do {
    const page = await request<{ items: T[]; next_cursor?: string | null }>(path, {
      ...options, query: { ...filters, cursor },
    });
    items.push(...page.items);
    cursor = page.next_cursor ?? undefined;
    if (cursor) {
      if (visited.has(cursor)) throw new ApiError(502, { code: 'invalid_cursor', message: 'API trả cursor lặp.' });
      visited.add(cursor);
    }
  } while (cursor);
  return { items, next_cursor: null };
}

// --- Tasks ---

/** Đọc MỘT trang task (default 50 / max 100 theo ADR 007). Trang sau qua `cursor`
 * từ `next_cursor`; UI phân trang tự quản cursor thay vì kéo toàn bộ danh sách. */
export function listTasksPage({ cursor, ...options }: CallOptions & { cursor?: string }): Promise<TaskPage> {
  return request<TaskPage>('/tasks', { ...options, query: { cursor } });
}

export function getTask(taskId: string, options: CallOptions): Promise<TaskView> {
  return request<TaskView>(`/tasks/${encodeURIComponent(taskId)}`, options);
}

// --- Conversations / messages / requests / runs ---

export function listConversations(options: CallOptions): Promise<ConversationPage> {
  return listAllPages<ConversationView>('/conversations', options);
}

export function listMessages(conversationId: string, options: CallOptions): Promise<MessagePage> {
  return listAllPages<Message>(`/conversations/${encodeURIComponent(conversationId)}/messages`, options);
}

export function createConversation(targetAgentId: string, options: CallOptions): Promise<ConversationView> {
  return request<ConversationView>('/conversations', {
    ...options,
    method: 'POST',
    body: { target_agent_id: targetAgentId },
  });
}

/**
 * Xóa mềm hội thoại riêng (chỉ người tạo): biến khỏi danh sách, đọc lại trả 404; gọi lại vẫn 204.
 * 409 `conversation_busy` khi còn việc đang chạy/chờ; 409 `conversation_not_deletable` với phòng / hội thoại của lịch chạy.
 */
export function deleteConversation(conversationId: string, options: CallOptions): Promise<void> {
  return request<void>(`/conversations/${encodeURIComponent(conversationId)}`, { ...options, method: 'DELETE' });
}

/**
 * Spec 140 D18: đặt tên hội thoại riêng (chỉ người tạo); `null` = quay về tên tự động. 409 `version_conflict` khi hội
 * thoại vừa đổi ở nơi khác; 409 `conversation_not_renamable` với phòng.
 */
export function renameConversation(conversationId: string, title: string | null, expectedVersion: number,
  options: CallOptions): Promise<ConversationView> {
  return request<ConversationView>(`/conversations/${encodeURIComponent(conversationId)}`, {
    ...options, method: 'PATCH', body: { title, expected_version: expectedVersion },
  });
}

export type FeedbackCategory = Schemas['SubmitFeedbackCommand']['category'];
export type FeedbackReceipt = Schemas['FeedbackReceipt'];
/** Spec 140 §7: gửi góp ý cho admin; 429 `feedback_rate_limited` khi quá 20 góp ý trong 24 giờ. */
export function submitFeedback(body: Schemas['SubmitFeedbackCommand'], options: CallOptions): Promise<FeedbackReceipt> {
  return request<FeedbackReceipt>('/feedback', { ...options, method: 'POST', body });
}

/** Spec 140 D4: tin nhắn và tệp khớp mọi từ của `q` (không dấu) trong hội thoại người xem đọc được, mới nhất trước. */
export function searchWorkspace(q: string, options: CallOptions & { limit?: number }): Promise<SearchResults> {
  const { limit, ...rest } = options;
  return request<SearchResults>('/search', { ...rest, query: { q, limit } });
}

/**
 * Body của `POST /conversations/{id}/messages`. `follow_up_assignment_id` (wireframe phòng 04/10): nhắn tiếp trong luồng
 * của một việc đã xong — việc mới giao cùng agent (`target_agent_id`), tiếp nối assignment đó. Phòng (mục A): không gửi
 * `target_agent_id` (agent lấy từ `mentions`), trừ khi nhắn tiếp trong luồng; hội thoại riêng vẫn gửi. Backend đang đổi
 * `target_agent_id` thành tùy chọn (chưa có trong `schema.d.ts`).
 */
export type PostMessageBody = Omit<Schemas['PostMessageCommand'], 'target_agent_id'> & {
  target_agent_id?: string;
  follow_up_assignment_id?: string;
};

export function postMessage(
  conversationId: string,
  body: PostMessageBody,
  options: CallOptions
): Promise<AcceptedRequest> {
  // 202: backend mới nhận request, chưa có kết quả; FE phải đọc lại request/run để biết trạng thái.
  return request<AcceptedRequest>(`/conversations/${encodeURIComponent(conversationId)}/messages`, {
    ...options,
    method: 'POST',
    body,
  });
}

/** Spec 060: báo đang (`true`) hoặc thôi (`false`) nhập tin; thành viên khác của hội thoại thấy chỉ báo qua stream. */
export function setTyping(conversationId: string, typing: boolean, options: CallOptions): Promise<void> {
  return request<void>(`/conversations/${encodeURIComponent(conversationId)}/typing`, {
    ...options, method: 'POST', body: { typing },
  });
}

export type ConversationReadView = Schemas['ConversationReadView'];
/** Spec 140 §6 (AC-3): đã thấy tới tin `throughSequence`; danh sách hội thoại tính `unread` từ mốc này (mốc chỉ tăng). */
export function markConversationRead(conversationId: string, throughSequence: number,
  options: CallOptions): Promise<ConversationReadView> {
  return request<ConversationReadView>(`/conversations/${encodeURIComponent(conversationId)}/read`, {
    ...options, method: 'POST', body: { through_sequence: throughSequence },
  });
}

export function listRequests(conversationId: string, options: CallOptions): Promise<RequestPage> {
  return listAllPages<RequestView>(`/conversations/${encodeURIComponent(conversationId)}/requests`, options);
}

export type RequestQueueView = Schemas['RequestQueueView'];

// --- Tóm tắt hội thoại (Spec 055 §7): chỉ đọc; quyền như đọc history hội thoại ---
export type ConversationSummaryView = Schemas['ConversationSummaryView'];
export type ConversationSummaryLineView = Schemas['ConversationSummaryLineView'];

export function listConversationSummaries(conversationId: string, options: CallOptions): Promise<Schemas['ConversationSummaryPage']> {
  return listAllPages<ConversationSummaryView>(`/conversations/${encodeURIComponent(conversationId)}/summaries`, options);
}

// --- Trao đổi giữa agent (Spec 037): chỉ đọc; quyền như đọc history hội thoại ---
export type AgentThreadSummary = Schemas['AgentThreadSummary'];
export type AgentThreadView = Schemas['AgentThreadView'];
export type AgentThreadItem = Schemas['AgentThreadItem'];
export type AgentThreadStatus = Schemas['AgentThreadSummary']['status'];

export function listAgentThreads(conversationId: string, options: CallOptions): Promise<Schemas['AgentThreadPage']> {
  return listAllPages<AgentThreadSummary>(`/conversations/${encodeURIComponent(conversationId)}/threads`, options);
}

export function getAgentThread(conversationId: string, threadId: string, options: CallOptions): Promise<AgentThreadView> {
  return request<AgentThreadView>(
    `/conversations/${encodeURIComponent(conversationId)}/threads/${encodeURIComponent(threadId)}`, options);
}

/** Hủy request còn đang xếp hàng (chưa chạy); 409 khi request đã chạy hoặc version khác. */
export function cancelRequest(requestId: string, expectedVersion: number, options: CallOptions): Promise<RequestView> {
  return request<RequestView>(`/requests/${encodeURIComponent(requestId)}/cancel`, {
    ...options,
    method: 'POST',
    body: { expected_version: expectedVersion },
  });
}

/** Spec 030 B1: hủy request đang chờ người (cả cây run dừng, phiếu duyệt đang chờ hết hạn); 409 khi đang xử lý. */
export function cancelWaitingRequest(requestId: string, expectedVersion: number, options: CallOptions): Promise<RequestView> {
  return request<RequestView>(`/requests/${encodeURIComponent(requestId)}/cancel-waiting`, {
    ...options,
    method: 'POST',
    body: { expected_version: expectedVersion },
  });
}

/** Spec 045: tạm dừng request đang chạy; mọi run dừng ở điểm an toàn kế tiếp (`pause_state` pausing → paused). */
export function pauseRequest(requestId: string, expectedVersion: number, options: CallOptions): Promise<RequestView> {
  return request<RequestView>(`/requests/${encodeURIComponent(requestId)}/pause`, {
    ...options,
    method: 'POST',
    body: { expected_version: expectedVersion },
  });
}

/** Spec 045: tiếp tục request đã tạm dừng; `text` = chỉ dẫn mới (bỏ trống = chạy tiếp như cũ). */
export function resumeRequest(requestId: string, expectedVersion: number, text: string | undefined,
  options: CallOptions): Promise<RequestView> {
  return request<RequestView>(`/requests/${encodeURIComponent(requestId)}/resume`, {
    ...options,
    method: 'POST',
    body: { expected_version: expectedVersion, ...(text ? { text } : {}) },
  });
}

/** Spec 055 §4: Điều hướng riêng một run đang chạy; run nhận chỉ dẫn ở lượt model kế tiếp. Chỉ requester. */
export function postRunGuidance(runId: string, body: Schemas['RunGuidanceCommand'],
  options: CallOptions): Promise<Schemas['GuidanceReceipt']> {
  return request(`/runs/${encodeURIComponent(runId)}/guidance`, { ...options, method: 'POST', body });
}

/** Spec 055 §4: Dừng riêng một run (run con: kết quả một phần, cha làm tiếp; run gốc: như hủy request). */
export function stopRun(runId: string, options: CallOptions): Promise<RunView> {
  return request<RunView>(`/runs/${encodeURIComponent(runId)}/stop`, { ...options, method: 'POST', body: {} });
}

export function getRun(runId: string, options: CallOptions): Promise<RunView> {
  return request<RunView>(`/runs/${encodeURIComponent(runId)}`, options);
}

// --- Approvals / effect ---

export function getApproval(proposalId: string, options: CallOptions): Promise<ApprovalView> {
  return request<ApprovalView>(`/approvals/${encodeURIComponent(proposalId)}`, options);
}

export function postDecision(
  proposalId: string,
  body: DecisionCommand,
  options: CallOptions
): Promise<DecisionReceipt> {
  // 202: decision đã ghi nhận, effect do worker chạy sau nên accepted khác succeeded (Spec 004 §3).
  return request<DecisionReceipt>(`/approvals/${encodeURIComponent(proposalId)}/decisions`, {
    ...options,
    method: 'POST',
    body,
  });
}

export function getEffect(
  proposalId: string,
  revision: number,
  options: CallOptions
): Promise<EffectView> {
  return request<EffectView>(`/approvals/${encodeURIComponent(proposalId)}/effect`, {
    ...options,
    query: { revision },
  });
}

// --- Notifications ---

/** `unread`: chỉ thông báo chưa đọc (Spec 096 — "Cần bạn xử lý"); không truyền: cả lịch sử (chuông). */
export function listNotifications(options: CallOptions & { unread?: boolean }): Promise<NotificationPage> {
  const { unread, ...call } = options;
  return listAllPages<NotificationView>('/notifications', call, unread ? { unread: 'true' } : {});
}

/** Số trên chuông (Spec 096 §2): server đếm sau khi dọn thông báo có việc đã đóng. */
export function getUnreadNotificationCount(options: CallOptions): Promise<NotificationUnreadCount> {
  return request<NotificationUnreadCount>('/notifications/unread-count', options);
}

/** "Đọc tất cả" một request (Spec 096 §2). */
export function markAllNotificationsRead(options: CallOptions): Promise<NotificationReadAllResult> {
  return request<NotificationReadAllResult>('/notifications/read-all', { ...options, method: 'POST', body: {} });
}

export function markNotificationRead(
  notificationId: string,
  options: CallOptions
): Promise<NotificationView> {
  return request<NotificationView>(`/notifications/${encodeURIComponent(notificationId)}/read`, {
    ...options,
    method: 'POST',
    body: {},
  });
}

export function postRunReply(runId: string, body: Schemas['RunReplyCommand'], options: CallOptions): Promise<Schemas['ReplyReceipt']> {
  return request(`/runs/${encodeURIComponent(runId)}/replies`, { ...options, method: 'POST', body });
}

// --- Tranh luận có điều phối (Spec 019): đọc theo quyền đọc run; phân xử đi qua reply của wait ---
export type DebateView = Schemas['DebateView'];
export type DebateJudgmentCommand = Schemas['DebateJudgmentCommand'];
// Spec 086: thẻ trắc nghiệm trên tin câu hỏi (`Message.choices`); trả lời qua `postRunReply` với `choice_answers` thay
// `text` (server dựng chữ của tin trả lời).
export type ChoiceQuestionView = Schemas['ChoiceQuestionView'];
export type ChoiceAnswerView = Schemas['ChoiceAnswerView'];
export type ChoiceOptionView = Schemas['ChoiceOptionView'];
export type ChoiceAnswerCommand = Schemas['ChoiceAnswerCommand'];
export function getRunDebate(runId: string, options: CallOptions): Promise<DebateView> {
  return request(`/runs/${encodeURIComponent(runId)}/debate`, options);
}

// --- Kế hoạch của run (Spec 042, plan & execute): đọc theo quyền đọc run; quyết định qua postDecision (kèm `plan` khi sửa) ---
export type PlanView = Schemas['PlanView'];
export type PlanVersionView = Schemas['PlanVersionView'];
export type PlanStepView = Schemas['PlanStepView'];
export type PlanEditCommand = Schemas['PlanEditCommand'];
export type PlanStepStatus = Schemas['PlanStepView']['status'];
export function getRunPlan(runId: string, options: CallOptions): Promise<PlanView> {
  return request(`/runs/${encodeURIComponent(runId)}/plan`, options);
}

// --- Sandbox chạy code (Spec 024): đọc theo quyền đọc run; code/output ẩn khi mất quyền nguồn ---
export type SandboxExecutionsView = Schemas['SandboxExecutionsView'];
export type SandboxExecutionView = Schemas['SandboxExecutionView'];
export function getRunSandboxExecutions(runId: string, options: CallOptions): Promise<SandboxExecutionsView> {
  return request(`/runs/${encodeURIComponent(runId)}/sandbox-executions`, options);
}

// --- Dòng hoạt động của run (Spec 025): bước model, tool (args rút gọn), sandbox, giao việc; theo quyền đọc run ---
export type RunActivityView = Schemas['RunActivityView'];
export type RunActivityItem = Schemas['RunActivityItemView'];
/** Spec 137: tài khoản connector mà lời gọi tool cần (thẻ "Kết nối" dưới câu trả lời). */
export type ConnectionNeeded = Schemas['ConnectionNeededView'];
export function getRunActivity(runId: string, options: CallOptions): Promise<RunActivityView> {
  return request(`/runs/${encodeURIComponent(runId)}/activity`, options);
}

// --- File tải lên hội thoại (Spec 026) ---
export type ConversationFileView = Schemas['ConversationFileView'];
export type MessageAttachment = Schemas['MessageAttachment'];

export function listConversationFiles(conversationId: string, options: CallOptions): Promise<Schemas['ConversationFilePage']> {
  return request(`/conversations/${encodeURIComponent(conversationId)}/files`, options);
}

/** Spec 140 §8b (CV-12): phần xem trước của file (bảng: cột + dòng đầu; chữ/tài liệu: ký tự đầu), quyền như tải về. */
export type FilePreviewView = Schemas['FilePreviewView'];
export function getFilePreview(fileId: string, options: CallOptions): Promise<FilePreviewView> {
  return request(`/files/${encodeURIComponent(fileId)}/preview`, options);
}

export function deleteConversationFile(fileId: string, options: CallOptions): Promise<ConversationFileView> {
  return request(`/files/${encodeURIComponent(fileId)}`, { ...options, method: 'DELETE' });
}

/**
 * Tải một file lên hội thoại (multipart) qua XMLHttpRequest để có tiến độ tải lên (`onProgress`: 0–1).
 * Lỗi parse về `ApiError` như request JSON (415 sai loại, 413 quá lớn, 422 nội dung không khớp đuôi…).
 */
export function uploadConversationFile(
  conversationId: string,
  file: File,
  options: CallOptions & { onProgress?: (fraction: number) => void }
): Promise<ConversationFileView> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', buildUrl(`/conversations/${encodeURIComponent(conversationId)}/files`));
    xhr.setRequestHeader('Accept', 'application/json');
    for (const [name, value] of Object.entries(identityHeaders(options.devUser))) xhr.setRequestHeader(name, value);
    xhr.setRequestHeader(IDEMPOTENCY_KEY_HEADER, newIdempotencyKey());
    xhr.upload.onprogress = event => {
      if (event.lengthComputable && options.onProgress) options.onProgress(event.loaded / event.total);
    };
    xhr.onerror = () => reject(new ApiError(0, { code: 'network_error', message: 'Không gọi được API.', retryable: true }));
    xhr.onabort = () => reject(new DOMException('aborted', 'AbortError'));
    xhr.onload = () => {
      let body: Partial<ErrorBody> & Record<string, unknown> = {};
      try {
        body = JSON.parse(xhr.responseText) as typeof body;
      } catch {
        // giữ body rỗng
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(body as unknown as ConversationFileView);
        return;
      }
      const retryAfter = Number.parseInt(xhr.getResponseHeader('Retry-After') ?? '', 10);
      reject(new ApiError(xhr.status, {
        ...body,
        message: typeof body.message === 'string' && body.message ? body.message : `HTTP ${xhr.status}`,
      }, Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : null));
    };
    options.signal?.addEventListener('abort', () => xhr.abort());
    const form = new FormData();
    form.append('file', file, file.name);
    xhr.send(form);
  });
}

/** Nội dung file (Blob) theo quyền đọc hội thoại; `inline` chỉ có tác dụng với ảnh (thumbnail). */
export async function fetchFileContent(
  fileId: string,
  options: CallOptions & { inline?: boolean }
): Promise<Blob> {
  let response: Response;
  try {
    response = await fetch(buildUrl(`/files/${encodeURIComponent(fileId)}/content`,
      options.inline ? { disposition: 'inline' } : undefined), {
      headers: identityHeaders(options.devUser),
      signal: options.signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    throw new ApiError(0, { code: 'network_error', message: 'Không gọi được API.', retryable: true });
  }
  if (!response.ok) throw await errorFromResponse(response);
  return response.blob();
}

// --- Routine: cấu hình và chạy thủ công ---
export type RoutineView = Schemas['RoutineView'];
export type CreateRoutineCommand = Schemas['CreateRoutineCommand'];
export type UpdateRoutineCommand = Schemas['UpdateRoutineCommand'];
export function listRoutines(options: CallOptions): Promise<Schemas['RoutinePage']> {
  return listAllPages<RoutineView>('/routines', options);
}
export function createRoutine(body: CreateRoutineCommand, options: CallOptions): Promise<RoutineView> {
  return request('/routines', { ...options, method: 'POST', body });
}
export function updateRoutine(id: string, body: UpdateRoutineCommand, options: CallOptions): Promise<RoutineView> {
  return request(`/routines/${encodeURIComponent(id)}`, { ...options, method: 'PATCH', body });
}
export function triggerRoutine(id: string, options: CallOptions): Promise<Schemas['RoutineTriggerReceipt']> {
  return request(`/routines/${encodeURIComponent(id)}/trigger`, { ...options, method: 'POST', body: {} });
}
export type RoutineWebhookSecret = Schemas['RoutineWebhookSecret'];
/** Spec 165 §3: bật webhook hoặc đổi khóa (khóa cũ hết hiệu lực); khóa chỉ có trong kết quả này. */
export function createRoutineWebhook(id: string, options: CallOptions): Promise<RoutineWebhookSecret> {
  return request(`/routines/${encodeURIComponent(id)}/webhook`, { ...options, method: 'POST' });
}
export function deleteRoutineWebhook(id: string, options: CallOptions): Promise<RoutineView> {
  return request(`/routines/${encodeURIComponent(id)}/webhook`, { ...options, method: 'DELETE' });
}

/** Load từng child bằng route có kiểm quyền; không suy ra dữ liệu từ parent.
 * `settled`: run đã kết thúc đọc được ở lần trước trong cùng phiên xem hội thoại (trạng thái cuối không đổi nữa) — dùng
 * lại, không GET lại; vẫn đi tiếp xuống `child_refs` của nó (child chưa kết thúc vẫn được đọc).
 * `hintIds`: run con đoán trước (vd `child_run_id` của trao đổi giữa agent), đọc cùng lượt với run gốc thay vì chờ
 * `child_refs` của cha (Spec 140 D16). Chỉ giữ run thuộc cây của run gốc; đọc gợi ý lỗi thì đọc lại như child thường. */
export async function loadRunTree(rootIds: string[], options: CallOptions,
  settled?: ReadonlyMap<string, RunView>, hintIds: readonly string[] = []): Promise<RunView[]> {
  const runs = new Map<string, RunView>();
  const hinted = new Set(hintIds.filter(id => !rootIds.includes(id)));
  let pending = [...new Set([...rootIds, ...hinted])];
  while (pending.length) {
    const batch = await Promise.all(pending.map(id => settled?.get(id) ?? (hinted.has(id)
      ? getRun(id, options).catch((cause: unknown) => { if (options.signal?.aborted) throw cause; return null; })
      : getRun(id, options))));
    hinted.clear();
    for (const run of batch) if (run) runs.set(run.run_id, run);
    pending = [...new Set(batch.flatMap(run => run?.child_refs ?? []))].filter(id => !runs.has(id));
  }
  if (!hintIds.length) return [...runs.values()];
  const tree = new Set<string>();
  const stack = [...rootIds];
  for (let id = stack.pop(); id !== undefined; id = stack.pop()) {
    const run = runs.get(id);
    if (!run || tree.has(id)) continue;
    tree.add(id);
    stack.push(...run.child_refs);
  }
  return [...runs.values()].filter(run => tree.has(run.run_id));
}

// --- Nội dung bàn giao và evidence theo quyền hiện hành ---
export type TaskDetailView = Schemas['TaskDetailView'];
export type SourceContentView = Schemas['SourceContentView'];
export function getTaskDetail(taskId: string, options: CallOptions): Promise<TaskDetailView> {
  return request(`/tasks/${encodeURIComponent(taskId)}/detail`, options);
}
export function getSourceContent(sourceId: string, expectedHash: string, options: CallOptions): Promise<SourceContentView> {
  return request(`/sources/${encodeURIComponent(sourceId)}`, { ...options, query: { expected_hash: expectedHash } });
}


// --- Human task (Spec 009 §3) ---
export type SubmitTaskResultCommand = Schemas['SubmitTaskResultCommand'];
export type TaskResultReceipt = Schemas['TaskResultReceipt'];
export type HumanTaskResultView = Schemas['HumanTaskResultView'];
export function submitTaskResult(taskId: string, body: SubmitTaskResultCommand, options: CallOptions): Promise<TaskResultReceipt> {
  return request(`/tasks/${encodeURIComponent(taskId)}/result`, { ...options, method: 'POST', body });
}
export function cancelTask(taskId: string, body: Schemas['CancelTaskCommand'], options: CallOptions): Promise<TaskResultReceipt> {
  return request(`/tasks/${encodeURIComponent(taskId)}/cancel`, { ...options, method: 'POST', body });
}

// --- Member / Template (Spec 009 §2, §10) ---
/**
 * Spec 057 §2: tài khoản Google của người trong danh bạ — `google_email` (email admin đã nhập, lowercase) và
 * `google_linked` (đã đăng nhập Google lần đầu, đã lưu `sub`). Backend đang thêm; khai cục bộ tới khi sinh lại
 * `schema.d.ts` từ contract.
 */
export interface MemberGoogleIdentity {
  google_email?: string | null;
  google_linked?: boolean;
}
export type MemberView = Schemas['MemberView'] & MemberGoogleIdentity;
export type MemberPage = Omit<Schemas['MemberPage'], 'items'> & { items: MemberView[] };
export type TemplateSummaryView = Schemas['TemplateSummaryView'];
export type StepApprovalView = Schemas['StepApprovalView'];
export type SkillOption = Schemas['SkillOption'];
/** Danh bạ org (mọi trang); lọc kind/role do API làm. */
export function listMembers(options: CallOptions & { kind?: 'user' | 'agent'; role?: string }): Promise<MemberPage> {
  const { kind, role, ...rest } = options;
  return listAllPages<MemberView>('/members', rest, { kind, role });
}
export function getMember(memberId: string, options: CallOptions): Promise<MemberView> {
  return request(`/members/${encodeURIComponent(memberId)}`, options);
}
/**
 * Spec 057 §2: admin (`role.manage`) nhập/đổi email Google của một người (đổi email → bỏ `sub` đã lưu) hoặc gỡ liên
 * kết (phiên Google đang mở của người đó bị thu hồi). 409 = email đã thuộc người khác; 403 = thiếu `role.manage`.
 * Body response chưa chốt trong spec — FE chỉ đọc lại danh bạ sau khi lưu.
 */
export function setMemberGoogleIdentity(memberId: string, body: { email: string; expected_version?: number },
  options: CallOptions): Promise<unknown> {
  return request(`/members/${encodeURIComponent(memberId)}/google-identity`, { ...options, method: 'PUT', body });
}
export function deleteMemberGoogleIdentity(memberId: string, options: CallOptions): Promise<unknown> {
  return request(`/members/${encodeURIComponent(memberId)}/google-identity`, { ...options, method: 'DELETE' });
}
export function getCurrentTemplate(options: CallOptions): Promise<TemplateSummaryView> {
  return request('/templates/current', options);
}

export type AgentSummary = Schemas['AgentSummary'];
export type AgentConfigurationView = Schemas['AgentConfigurationView'];
export type CreateConfigurationRevisionCommand = Schemas['CreateConfigurationRevisionCommand'];
export const listAgents = (options: CallOptions, cursor?: string) => request<Schemas['AgentPage']>('/agents', { ...options, query: { cursor } });
/** Mọi agent của Template hiện hành (GET /agents, mọi trang). */
export const listAllAgents = (options: CallOptions) => listAllPages<AgentSummary>('/agents', options);
export const getAgentConfiguration = (id: string, options: CallOptions) => request<AgentConfigurationView>(`/agents/${encodeURIComponent(id)}/configuration`, options);
export const saveAgentConfiguration = (id: string, body: CreateConfigurationRevisionCommand, options: CallOptions) => request<Schemas['AgentConfigurationRevisionView']>(`/agents/${encodeURIComponent(id)}/configuration-revisions`, { ...options, method: 'POST', body });

// --- Agent ghim của người dùng (Spec 040): tối đa max_pins agent, lưu đè cả danh sách theo thứ tự ---
export type AgentActivityView = Schemas['AgentActivityView'];
export type AgentActivityItem = Schemas['AgentActivityItem'];
/** Agent đang có run hoạt động do chính viewer khởi tạo (kể cả run con); agent không có trong danh sách là không có việc. */
export const getAgentActivity = (options: CallOptions) => request<AgentActivityView>('/agent-activity', options);

// --- Hoạt động của chính viewer (Spec 166, AC-1): đang làm, đã lên lịch, đã xong 7 ngày; lọc một agent ---
export type ActivityView = Schemas['ActivityView'];
export type ActivityWorkItem = Schemas['ActivityWorkItem'];
export const getActivity = ({ agentId, limit, cursor }: { agentId?: string; limit?: number; cursor?: string }, options: CallOptions) =>
  request<ActivityView>('/activity', { ...options, query: { agent_id: agentId, limit, cursor } });

export type AgentPinsView = Schemas['AgentPinsView'];
export const getAgentPins = (options: CallOptions) => request<AgentPinsView>('/agent-pins', options);
export const saveAgentPins = (agentIds: string[], options: CallOptions) =>
  request<AgentPinsView>('/agent-pins', { ...options, method: 'PUT', body: { agent_ids: agentIds } });

// Agent ẩn khỏi thanh bên (Spec 140 §6, AG-4): chỉ đổi thanh bên của chính mình.
export type HiddenAgentsView = Schemas['HiddenAgentsView'];
export const getHiddenAgents = (options: CallOptions) => request<HiddenAgentsView>('/hidden-agents', options);
export const saveHiddenAgents = (agentIds: string[], options: CallOptions) =>
  request<HiddenAgentsView>('/hidden-agents', { ...options, method: 'PUT', body: { agent_ids: agentIds } });

// Mục dùng được của chính người dùng (Spec 140 PR 8b): một lần đọc thay các lần gọi thử 403 khi mở app.
export type AccessView = Schemas['AccessView'];
export const getAccess = (options: CallOptions) => request<AccessView>('/me/access', options);

// --- Thông báo ngoài app (Spec 168): agent tắt thông báo, hiện diện, thiết bị nhận web push ---

export type MutedAgentsView = Schemas['MutedAgentsView'];
export const getMutedAgents = (options: CallOptions) => request<MutedAgentsView>('/muted-agents', options);
export const saveMutedAgents = (agentIds: string[], options: CallOptions) =>
  request<MutedAgentsView>('/muted-agents', { ...options, method: 'PUT', body: { agent_ids: agentIds } });

export const reportPresence = (deviceId: string, active: boolean, options: CallOptions & { keepalive?: boolean }) =>
  request<void>('/presence', { ...options, method: 'PUT', body: { device_id: deviceId, active } });

export type PushConfigView = Schemas['PushConfigView'];
export type PushDeviceView = Schemas['PushDeviceView'];
export type SubscribePushCommand = Schemas['SubscribePushCommand'];
export const getPushConfig = (options: CallOptions) => request<PushConfigView>('/push/config', options);
export const listPushDevices = (options: CallOptions) =>
  request<Schemas['PushDeviceList']>('/push/subscriptions', options);
export const subscribePushDevice = (body: SubscribePushCommand, options: CallOptions) =>
  request<PushDeviceView>('/push/subscriptions', { ...options, method: 'POST', body });
export const unsubscribePushDevice = (subscriptionId: string, options: CallOptions) =>
  request<void>(`/push/subscriptions/${encodeURIComponent(subscriptionId)}`, { ...options, method: 'DELETE' });

// --- Memory bền của agent (F16): kho /memories theo (org, agent); cần memory.read/memory.write ---
export type AgentMemoryPage = Schemas['MemoryPage'];
export type AgentMemoryFileView = Schemas['MemoryFileView'];
export type AgentMemoryContent = Schemas['MemoryFileContent'];
/** Danh sách file memory của agent (path, revision, kích thước); 403 nếu không có memory.read. */
export const getAgentMemory = (agentId: string, options: CallOptions) =>
  request<AgentMemoryPage>(`/agents/${encodeURIComponent(agentId)}/memory`, options);
export const getAgentMemoryContent = (agentId: string, path: string, options: CallOptions) =>
  request<AgentMemoryContent>(`/agents/${encodeURIComponent(agentId)}/memory/content`,
    { ...options, query: { path } });
/** Ghi đè nguyên một file memory (tương đương lệnh `create` của tool); lịch sử đầy đủ giữ phía backend. */
export const saveAgentMemoryContent = (agentId: string, path: string, content: string, options: CallOptions) =>
  request<AgentMemoryContent>(`/agents/${encodeURIComponent(agentId)}/memory/content`,
    { ...options, method: 'PUT', body: { path, content } });
/** Xóa một file (hoặc nhánh thư mục ảo); trả danh sách path đã xóa. */
export const deleteAgentMemoryContent = (agentId: string, path: string, options: CallOptions) =>
  request<Schemas['MemoryDeletedReceipt']>(`/agents/${encodeURIComponent(agentId)}/memory/content`,
    { ...options, method: 'DELETE', query: { path } });

// --- Preference của người dùng (Spec 054 §1): chế độ duyệt `auto` | `plan_first`, áp cho request kế tiếp ---
// Spec 057 Q14: `calendar_freebusy_shared` (mặc định true) — cho đồng nghiệp xem khối bận khi tìm giờ họp. Backend đang
// thêm; khai cục bộ. FE luôn gửi kèm cả `approval_mode` hiện hành nên PUT hợp lệ dù field nào là bắt buộc.
export type UserPreferencesView = Schemas['UserPreferencesView'] & { calendar_freebusy_shared?: boolean };
export type UpdateUserPreferencesCommand = Schemas['UpdateUserPreferencesCommand'] & { calendar_freebusy_shared?: boolean };
export type ApprovalMode = UserPreferencesView['approval_mode'];
// Spec 140 §5: ngôn ngữ của tài khoản (null = chưa chọn) và preference thông báo kênh × nhóm.
export type AccountLocale = NonNullable<UserPreferencesView['locale']>;
export type NotificationPreferences = Schemas['NotificationPreferencesView'];
export type NotificationCategory = keyof NotificationPreferences['categories'];
export type NotificationOptionalChannel = keyof Schemas['NotificationChannelsCommand'];
export const getUserPreferences = (options: CallOptions) => request<UserPreferencesView>('/me/preferences', options);
export const saveUserPreferences = (body: UpdateUserPreferencesCommand, options: CallOptions) =>
  request<UserPreferencesView>('/me/preferences', { ...options, method: 'PUT', body });

// --- Phòng (Spec 055 slice 4): phòng của Template mà người dùng là thành viên; mở = tạo lười hội thoại phòng ---
export type RoomView = Schemas['RoomView'];
export type RoomMemberView = Schemas['RoomMemberView'];
export type MessageShareReceipt = Schemas['MessageShareReceipt'];
export const listRooms = (options: CallOptions) => request<Schemas['RoomPage']>('/rooms', options);
export const openRoom = (roomId: string, options: CallOptions) =>
  request<RoomView>(`/rooms/${encodeURIComponent(roomId)}/open`, { ...options, method: 'POST' });
/** Q10.4: requester chia sẻ câu trả lời đang "xem riêng" với cả phòng. Chỉ gọi sau khi người dùng đã xác nhận: người
 * không đọc được nguồn sẽ đọc được chữ của câu trả lời (issue #109). */
export const shareMessage = (messageId: string, options: CallOptions) =>
  request<MessageShareReceipt>(`/messages/${encodeURIComponent(messageId)}/share`,
    { ...options, method: 'POST', body: { acknowledge_disclosure: true } });

// --- Tạo / tắt agent (Spec 014): options chỉ gồm thứ người dùng được gắn; 403 = không hiện nút tạo ---
export type AgentCreationOptions = Schemas['AgentCreationOptions'];
export type CreateAgentCommand = Schemas['CreateAgentCommand'];
export type AgentLifecycleReceipt = Schemas['AgentLifecycleReceipt'];
export const getAgentCreationOptions = (options: CallOptions) => request<AgentCreationOptions>('/agents/creation-options', options);
export const createAgent = (body: CreateAgentCommand, options: CallOptions) => request<AgentLifecycleReceipt>('/agents', { ...options, method: 'POST', body });
export const setAgentStatus = (id: string, body: Schemas['SetAgentStatusCommand'], options: CallOptions) => request<AgentLifecycleReceipt>(`/agents/${encodeURIComponent(id)}/status`, { ...options, method: 'POST', body });

// --- Trang Kết nối (Spec 016): cần connector.manage trên org; 403 = ẩn mục "Kết nối" ---
export type ConnectorDirectoryView = Schemas['ConnectorDirectoryView'];
export type ConnectorView = Schemas['ConnectorView'];
export type ConnectorPreviewView = Schemas['ConnectorPreviewView'];
export type ConnectorReceipt = Schemas['ConnectorReceipt'];
export const listConnectors = (options: CallOptions) => request<ConnectorDirectoryView>('/connectors', options);
export const previewConnectorTools = (id: string, options: CallOptions) =>
  request<ConnectorPreviewView>(`/connectors/${encodeURIComponent(id)}/tools`, options);
export type ConnectorAccountView = Schemas['ConnectorAccountView'];
export type ConnectorAccountLinkView = Schemas['ConnectorAccountLinkView'];
/** Spec 018: server tạo phiên đăng nhập tài khoản của org, trả authorization URL (state một lần, PKCE). Spec 130:
 * `accountId` = kết nối lại đúng tài khoản đó (server từ chối danh tính khác); bỏ trống = thêm tài khoản. */
export const startConnectorAccountLink = (id: string, options: CallOptions, accountId?: string) =>
  request<ConnectorAccountLinkView>(`/connectors/${encodeURIComponent(id)}/account-link`,
    { ...options, method: 'POST', body: accountId ? { account_id: accountId } : undefined });
// Spec 130 §9.2: nhiều tài khoản mỗi connector, sức khỏe từng tài khoản, tài khoản mặc định, tài sản.
export type ConnectedAccountView = Schemas['ConnectedAccountView'];
export type ConnectorAccountsView = Schemas['ConnectorAccountsView'];
export type AccountUnlinkOneReceipt = Schemas['AccountUnlinkOneReceipt'];
export type AccountHealth = ConnectedAccountView['health'];
export type ConnectorAssetsView = Schemas['ConnectorAssetsView'];
const accountPath = (scope: 'org' | 'my', id: string, accountId?: string) =>
  `/connectors/${scope === 'my' ? 'my/' : ''}${encodeURIComponent(id)}/accounts${accountId ? `/${encodeURIComponent(accountId)}` : ''}`;
export const listConnectorAccounts = (scope: 'org' | 'my', id: string, options: CallOptions) =>
  request<ConnectorAccountsView>(accountPath(scope, id), options);
/** Tài khoản mặc định: tool không chỉ định `account` dùng tài khoản này. */
export const setDefaultConnectorAccount = (scope: 'org' | 'my', id: string, accountId: string, options: CallOptions) =>
  request<ConnectorAccountsView>(`${accountPath(scope, id, accountId)}/default`, { ...options, method: 'POST' });
/** Ngắt một tài khoản: server thu hồi token với nhà cung cấp rồi xóa; tool của agent giữ nguyên. */
export const unlinkConnectorAccount = (scope: 'org' | 'my', id: string, accountId: string, options: CallOptions) =>
  request<AccountUnlinkOneReceipt>(accountPath(scope, id, accountId), { ...options, method: 'DELETE' });
/** Tài sản của một tài khoản (Page, ad account… Spec 132; file Drive đã chọn cho cAI, Spec 131 §5). */
export const listConnectorAssets = (scope: 'org' | 'my', id: string,
  options: CallOptions & { accountId?: string; kind?: string }) =>
  request<ConnectorAssetsView>(`/connectors/${scope === 'my' ? 'my/' : ''}${encodeURIComponent(id)}/assets`,
    { ...options, query: { account_id: options.accountId, kind: options.kind } });
export type ConnectorSpendCapView = Schemas['ConnectorSpendCapView'];
/** Spec 135: trần chi tiêu tháng của một tài khoản quảng cáo (đơn vị chính của tiền tệ tài khoản); `null` = bỏ trần.
 * Connector server chặn lệnh ghi có khoản chi cam kết vượt trần. */
export const setConnectorSpendCap = (id: string, adAccountId: string, monthlyCap: number | null, options: CallOptions) =>
  request<ConnectorSpendCapView>(`/connectors/${encodeURIComponent(id)}/spend-caps/${encodeURIComponent(adAccountId)}`,
    { ...options, method: 'PUT', body: { monthly_cap: monthlyCap } });
export type ConnectorPickerLinkView = Schemas['ConnectorPickerLinkView'];
/** Spec 131 §5: trang chọn file (Google Picker) của server cho một tài khoản; URL dùng một lần, hết hạn sau
 * `expires_in` giây. Chọn xong server đưa trình duyệt về trang Kết nối `?connector=…&picker=picked&count=…`. */
export const startConnectorPicker = (scope: 'org' | 'my', id: string, accountId: string, options: CallOptions) =>
  request<ConnectorPickerLinkView>(`${accountPath(scope, id, accountId)}/picker-link`, { ...options, method: 'POST' });
export type AccountMode = NonNullable<ConnectorView['account_mode']>;
export type ConnectorAccountModeView = Schemas['ConnectorAccountModeView'];
/** Spec 175 §5: chế độ tài khoản (Của từng người / Dùng chung) của connector có cả hai loại tài khoản, đặt ở org gốc;
 * `expected_version` = `account_mode_version` đang thấy (0 = chưa chọn), lệch → 409. */
export const setConnectorAccountMode = (id: string, body: Schemas['SetAccountModeCommand'], options: CallOptions) =>
  request<ConnectorAccountModeView>(`/connectors/${encodeURIComponent(id)}/account-mode`, { ...options, method: 'PUT', body });
export const enableConnector = (id: string, body: Schemas['EnableConnectorCommand'], options: CallOptions) =>
  request<ConnectorReceipt>(`/connectors/${encodeURIComponent(id)}/enable`, { ...options, method: 'POST', body });
export const disableConnector = (id: string, body: Schemas['DisableConnectorCommand'], options: CallOptions) =>
  request<ConnectorReceipt>(`/connectors/${encodeURIComponent(id)}/disable`, { ...options, method: 'POST', body });

// --- Thiết lập model của org (Spec 033): cần agent.configure trên mọi agent; 403 = ẩn mục "Cài đặt" ---
export type ModelSettingsView = Schemas['ModelSettingsView'];
export type UpdateModelSettingsCommand = Schemas['UpdateModelSettingsCommand'];
export type ModelSettingsRevisionView = Schemas['ModelSettingsRevisionView'];
export type ReasoningSummaryMode = ModelSettingsView['default_reasoning_summary'];
export const getModelSettings = (options: CallOptions) => request<ModelSettingsView>('/settings/model', options);
/** Lịch sử thiết lập, mới nhất trước (một trang). "Dùng lại" = PUT với giá trị của revision cũ. */
export const listModelSettingsRevisions = (options: CallOptions) =>
  request<Schemas['ModelSettingsRevisionPage']>('/settings/model/revisions', options);
export const updateModelSettings = (body: UpdateModelSettingsCommand, options: CallOptions) =>
  request<ModelSettingsView>('/settings/model', { ...options, method: 'PUT', body });

// --- Thiết lập của tổ chức (Spec 177 §3): múi giờ, giờ làm việc, hạn duyệt; admin ở org gốc, 403 = ẩn mục "Tổ chức" ---
export type OrgSettingsView = Schemas['OrgSettingsView'];
export type UpdateOrgSettingsCommand = Schemas['UpdateOrgSettingsCommand'];
export type OrgSettingField = Schemas['OrgSettingsView']['using_defaults'][number];
export const getOrgSettings = (options: CallOptions) => request<OrgSettingsView>('/settings/organization', options);
/** Trường không gửi = giữ, `null` = về mặc định; lệch `expected_version` → 409. */
export const updateOrgSettings = (body: UpdateOrgSettingsCommand, options: CallOptions) =>
  request<OrgSettingsView>('/settings/organization', { ...options, method: 'PUT', body });

// --- Khóa API riêng của org (BYOK, Spec 121): connector.manage ở org gốc; 403 = ẩn mục "Nhà cung cấp model" ---
export type ProviderKeysView = Schemas['ProviderKeysView'];
export type ProviderKeyView = Schemas['ProviderKeyView'];
export type ByokProvider = ProviderKeyView['provider'];
export type ModelUnavailableReason = NonNullable<ModelSettingsView['model_unavailable']>[string];
export const listProviderKeys = (options: CallOptions) => request<ProviderKeysView>('/settings/provider-keys', options);
/** Server kiểm khóa với provider (lời gọi miễn phí) rồi lưu mã hóa; không bao giờ trả lại khóa. */
export const saveProviderKey = (provider: ByokProvider, apiKey: string, options: CallOptions) =>
  request<ProviderKeysView>(`/settings/provider-keys/${provider}`, { ...options, method: 'PUT', body: { api_key: apiKey } });
export const removeProviderKey = (provider: ByokProvider, options: CallOptions) =>
  request<ProviderKeysView>(`/settings/provider-keys/${provider}`, { ...options, method: 'DELETE' });

// --- Usage và chi phí model (Spec 122): admin.view; 403 = ẩn mục "Sử dụng" ---
export type UsageReportView = Schemas['UsageReportView'];
export type UsageState = UsageReportView['state'];
/** Tháng `YYYY-MM` (UTC); không truyền = tháng hiện tại. */
export const getUsageReport = (month: string | null, options: CallOptions) =>
  request<UsageReportView>('/settings/usage', { ...options, query: { month: month ?? undefined } });

// --- Tài khoản Google cá nhân của chính mình (Spec 032): self-service qua owner rule S2 ---
export type MyConnectorsView = Schemas['MyConnectorsView'];
export type MyConnectorView = Schemas['MyConnectorView'];
export type MyAccountView = Schemas['MyAccountView'];
export type MyAccountLinkView = Schemas['MyAccountLinkView'];
export type MyAccountUnlinkReceipt = Schemas['MyAccountUnlinkReceipt'];
/** Mục connector cá nhân (user_oauth) + trạng thái tài khoản Google của chính caller. */
export const listMyConnectors = (options: CallOptions) => request<MyConnectorsView>('/connectors/my', options);
/** Server tạo phiên đăng nhập tài khoản cá nhân (subject = caller), trả authorization URL. */
export const startMyAccountLink = (id: string, options: CallOptions, accountId?: string) =>
  request<MyAccountLinkView>(`/connectors/my/${encodeURIComponent(id)}/account-link`,
    { ...options, method: 'POST', body: accountId ? { account_id: accountId } : undefined });
/** Ngắt tài khoản cá nhân của chính mình: server thu hồi token với Google rồi xóa bản ghi. */
export const deleteMyAccount = (id: string, options: CallOptions) =>
  request<MyAccountUnlinkReceipt>(`/connectors/my/${encodeURIComponent(id)}/account`, { ...options, method: 'DELETE' });
// Spec 164: đồng ý cho agent dùng tài khoản riêng của chính mình (thẻ "Cho phép", Cài đặt › Kết nối).
export type ConnectorConsentView = Schemas['ConnectorConsentView'];
export type ConnectorConsentsView = Schemas['ConnectorConsentsView'];
export type ConsentScope = ConnectorConsentView['scope'];
/** `always` của tôi; có `conversationId` thì thêm đồng ý "một lần" của tôi trong hội thoại đó. */
export const listMyConsents = (options: CallOptions & { conversationId?: string }) =>
  request<ConnectorConsentsView>('/connectors/my/consents', { ...options, query: { conversation_id: options.conversationId } });
/** `agentId` null = mọi agent (chỉ `always`); `once` cần `conversationId` của thẻ. */
export const grantMyConsent = (connectorId: string, body: Schemas['GrantConsentCommand'], options: CallOptions) =>
  request<ConnectorConsentView>(`/connectors/my/${encodeURIComponent(connectorId)}/consents`,
    { ...options, method: 'POST', body });
/** Thu hồi một đồng ý (204), hoặc mọi đồng ý của tôi khi không có `consentId` (trả số đã thu hồi). */
export const revokeMyConsent = (consentId: string | null, options: CallOptions) =>
  request<Schemas['ConsentsRevokedView'] | void>(
    consentId ? `/connectors/my/consents/${encodeURIComponent(consentId)}` : '/connectors/my/consents',
    { ...options, method: 'DELETE' });

// --- Dashboard quản trị chỉ đọc (Spec 013): cần admin.view trên org; chỉ metadata ---

export type AdminOverviewView = Schemas['AdminOverviewView'];
export type AdminAttentionItem = Schemas['AdminAttentionItem'];
export type AdminRunView = Schemas['AdminRunView'];
export type AdminRunPage = Schemas['AdminRunPage'];
export type AdminRunTraceView = Schemas['AdminRunTraceView'];
export type AdminAgentStatsView = Schemas['AdminAgentStatsView'];
export type AdminRunMetricsView = Schemas['AdminRunMetricsView'];
export type AdminMetricSeries = Schemas['AdminMetricSeries'];
export type AdminLlmMetricsView = Schemas['AdminLlmMetricsView'];
export type AdminFeedbackMetricsView = Schemas['AdminFeedbackMetricsView'];
export type AdminTraceListView = Schemas['AdminTraceListView'];
export type AdminTraceRowView = Schemas['AdminTraceRowView'];
export type AdminAgentStatView = Schemas['AdminAgentStatView'];
export type AdminTraceSpanView = Schemas['AdminTraceSpanView'];
export type AdminRequestView = Schemas['AdminRequestView'];
export type AdminRequestPage = Schemas['AdminRequestPage'];
export type AdminApprovalView = Schemas['AdminApprovalView'];
export type AdminApprovalPage = Schemas['AdminApprovalPage'];
export type AdminConnectorsView = Schemas['AdminConnectorsView'];
export type AdminAuditEventView = Schemas['AdminAuditEventView'];
export type AdminAuditPage = Schemas['AdminAuditPage'];
export type AdminFeedbackView = Schemas['AdminFeedbackView'];
export type AdminFeedbackPage = Schemas['AdminFeedbackPage'];
export type AdminTemplateVersionView = Schemas['AdminTemplateVersionView'];
export type AdminTemplateVersionPage = Schemas['AdminTemplateVersionPage'];
export type AdminTemplateDiffView = Schemas['AdminTemplateDiffView'];

/** Bộ lọc chung của list admin; giá trị rỗng/undefined bị bỏ khỏi query. */
export type AdminQuery = Record<string, string | number | undefined>;

function adminList<T>(path: string, options: CallOptions & { query?: AdminQuery }): Promise<T> {
  const query = Object.fromEntries(Object.entries(options.query ?? {}).filter(([, value]) => value !== '' && value !== undefined));
  return request<T>(`/admin/${path}`, { devUser: options.devUser, signal: options.signal, query });
}

/** Tổng quan 24 giờ; FE dùng 200/403 của route này để hiện/ẩn mục "Quản trị". */
export const getAdminOverview = (options: CallOptions) => request<AdminOverviewView>('/admin/overview', options);
export const listAdminRuns = (options: CallOptions & { query?: AdminQuery }) => adminList<AdminRunPage>('runs', options);
/** Các bước của một run đọc từ LangSmith qua backend (Spec 062): chỉ cấu trúc, không input/output. */
export const getAdminRunTrace = (runId: string, options: CallOptions) =>
  request<AdminRunTraceView>(`/admin/runs/${encodeURIComponent(runId)}/trace`, options);
/** Số liệu 24 giờ theo agent (số run, thành công/lỗi, thời lượng trung vị, phê duyệt chờ, số run theo giờ). */
export const getAdminAgentStats = (options: CallOptions) => request<AdminAgentStatsView>('/admin/agent-stats', options);
/** Trace theo thời gian cho tab Trace (kiểu Monitoring): thành công/lỗi, p50/p99, lời gọi tool; chỉ số đếm và thời lượng. */
export const getAdminRunMetrics = (params: { range: '24h' | '7d' | '14d'; groupBy: 'none' | 'agent' }, options: CallOptions) =>
  request<AdminRunMetricsView>('/admin/run-metrics', { ...options, query: { range: params.range, group_by: params.groupBy } });
/** Lời gọi LLM, token và chi phí theo thời gian, backend đọc từ LangSmith (cache ngắn). */
export const getAdminLlmMetrics = (params: { range: '24h' | '7d' | '14d'; groupBy: 'none' | 'model' }, options: CallOptions) =>
  request<AdminLlmMetricsView>('/admin/llm-metrics', { ...options, query: { range: params.range, group_by: params.groupBy } });
/** Điểm phản hồi của trace theo thời gian, đọc từ LangSmith. */
/** Token và chi phí theo thời gian từ sổ usage của cAI (Spec 122; không tách theo model). */
export const getAdminCostMetrics = (params: { range: '24h' | '7d' | '14d' }, options: CallOptions) =>
  request<AdminLlmMetricsView>('/admin/cost-metrics', { ...options, query: { range: params.range } });
export const getAdminFeedbackMetrics = (params: { range: '24h' | '7d' | '14d' }, options: CallOptions) =>
  request<AdminFeedbackMetricsView>('/admin/feedback-metrics', { ...options, query: { range: params.range } });
/** Danh sách trace gốc đọc từ LangSmith (chỉ trace của run thuộc org), cache ngắn ở backend. */
export const getAdminTraces = (params: { range: '24h' | '7d' | '14d' }, options: CallOptions) =>
  request<AdminTraceListView>('/admin/traces', { ...options, query: { range: params.range } });
export const listAdminRequests = (options: CallOptions & { query?: AdminQuery }) => adminList<AdminRequestPage>('requests', options);
export const listAdminApprovals = (options: CallOptions & { query?: AdminQuery }) => adminList<AdminApprovalPage>('approvals', options);
export const getAdminConnectors = (options: CallOptions) => request<AdminConnectorsView>('/admin/connectors', options);
export const listAdminAudit = (options: CallOptions & { query?: AdminQuery }) => adminList<AdminAuditPage>('audit', options);
/** Spec 140 §7: góp ý trong app, mới nhất trước (admin org gốc thấy cả góp ý từ space). */
export const listAdminFeedback = (options: CallOptions & { query?: AdminQuery }) => adminList<AdminFeedbackPage>('feedback', options);
export const listAdminTemplateVersions = (options: CallOptions & { query?: AdminQuery }) =>
  adminList<AdminTemplateVersionPage>('template-versions', options);
export const getAdminTemplateDiff = (fromVersion: number, toVersion: number, options: CallOptions) =>
  request<AdminTemplateDiffView>('/admin/template-versions/diff', { ...options, query: { from_version: fromVersion, to_version: toVersion } });

// --- Tab Role config (Spec 056): đọc cần admin.view; ghi cần role.manage, mỗi lưu = Template version mới ---

export type RoleConfigView = Schemas['RoleConfigView'];
export type RoleView = Schemas['RoleView'];
export type RolePermissionView = Schemas['RolePermissionView'];
/** Action gán được theo role (enum phía server); FE dùng để so cây dropdown. */
export type RoleAction = RolePermissionView['action'];
export type RoleWriteReceipt = Schemas['RoleWriteReceipt'];
export type CreateRoleCommand = Schemas['CreateRoleCommand'];
export type UpdateRoleCommand = Schemas['UpdateRoleCommand'];

/** Role + permission theo Template version hiện hành; `can_manage` để bật chế độ sửa. */
export const getAdminRoles = (options: CallOptions) => request<RoleConfigView>('/admin/roles', options);
export const createAdminRole = (body: CreateRoleCommand, options: CallOptions) =>
  request<RoleWriteReceipt>('/admin/roles', { ...options, method: 'POST', body });
export const updateAdminRole = (roleId: string, body: UpdateRoleCommand, options: CallOptions) =>
  request<RoleWriteReceipt>(`/admin/roles/${encodeURIComponent(roleId)}`, { ...options, method: 'PUT', body });
export const deleteAdminRole = (roleId: string, expectedTemplateVersion: number, options: CallOptions) =>
  request<RoleWriteReceipt>(`/admin/roles/${encodeURIComponent(roleId)}`, {
    ...options, method: 'DELETE', query: { expected_template_version: expectedTemplateVersion },
  });

// --- Ma trận Policy theo actor (Spec 069): đọc cần admin.view; ghi cần role.manage, mỗi lưu = Template version mới ---

export type RoleConnectorPolicyView = Schemas['RoleConnectorPolicyView'];
export type ConnectorColumnView = Schemas['ConnectorColumnView'];
export type UpdateRoleConnectorPolicyCommand = Schemas['UpdateRoleConnectorPolicyCommand'];
export type RoleConnectorPolicyReceipt = Schemas['RoleConnectorPolicyReceipt'];
/** Mức của role trên một đơn vị connector; không có khóa = Chưa khai. */
export type ConnectorLevel = NonNullable<Schemas['RoleConnectorLevelsView']['levels']>[string];

export const getRoleConnectorPolicy = (options: CallOptions) =>
  request<RoleConnectorPolicyView>('/admin/role-connector-policy', options);
/** Lưu các ô đã đổi (`null` = Chưa khai); ô không gửi giữ nguyên. */
export const updateRoleConnectorPolicy = (body: UpdateRoleConnectorPolicyCommand, options: CallOptions) =>
  request<RoleConnectorPolicyReceipt>('/admin/role-connector-policy', { ...options, method: 'PUT', body });

// --- Cấu hình Template + quản trị thành viên (Spec 061): đọc và ghi cần role.manage, mỗi lưu = Template version mới ---

export type TemplateConfigView = Schemas['TemplateConfigView'];
export type SaveTemplateConfigCommand = Schemas['SaveTemplateConfigCommand'];
export type TemplateConfigReceipt = Schemas['TemplateConfigReceipt'];
export type CreateMemberCommand = Schemas['CreateMemberCommand'];
export type UpdateMemberCommand = Schemas['UpdateMemberCommand'];
export type MemberWriteReceipt = Schemas['MemberWriteReceipt'];

/** Nội dung Template hiện hành (agents, skills, corpora, ...) + lựa chọn dropdown; 403 khi thiếu `role.manage`. */
/** `version`: nội dung một version cũ để nạp vào màn sửa (chỉ đọc; lưu lại mới tạo version mới). `template_id`: Template org
 * gốc sở hữu mà không dùng (bộ chọn Template, Spec 087 §5); vắng = Template org đang dùng. */
export const getTemplateConfig = ({ version, template_id, ...options }: CallOptions & { version?: number; template_id?: string }) => {
  const query = { ...(version ? { version } : {}), ...(template_id ? { template_id } : {}) };
  return request<TemplateConfigView>('/admin/template-config', { ...options, query: Object.keys(query).length ? query : undefined });
};
/** Spec 063 §3: một file trong thư mục skill (text; scripts/assets đọc từ kho blob) để xem ở màn Template. */
export const getTemplateSkillFile = ({ skill_id, path, version, template_id, ...options }: CallOptions & { skill_id: string; path: string; version?: number; template_id?: string }) =>
  request<Schemas['SkillFileView']>('/admin/template-config/skill-file', { ...options, query: { skill_id, path, ...(version ? { version } : {}), ...(template_id ? { template_id } : {}) } });
export const saveTemplateConfig = (body: SaveTemplateConfigCommand, options: CallOptions) =>
  request<TemplateConfigReceipt>('/admin/template-config', { ...options, method: 'PUT', body });
export const createAdminMember = (body: CreateMemberCommand, options: CallOptions) =>
  request<MemberWriteReceipt>('/admin/members', { ...options, method: 'POST', body });
export const updateAdminMember = (memberId: string, body: UpdateMemberCommand, options: CallOptions) =>
  request<MemberWriteReceipt>(`/admin/members/${encodeURIComponent(memberId)}`, { ...options, method: 'PUT', body });
export const deleteAdminMember = (memberId: string, expectedTemplateVersion: number, options: CallOptions) =>
  request<MemberWriteReceipt>(`/admin/members/${encodeURIComponent(memberId)}`, {
    ...options, method: 'DELETE', query: { expected_template_version: expectedTemplateVersion },
  });

// --- Lời mời vào tổ chức (Spec 114): admin org gốc mời qua email hoặc link; người được mời nhận ở trang /invite ---

export type InviteView = Schemas['InviteView'];
export type InvitePage = Schemas['InvitePage'];
export type InviteCreated = Schemas['InviteCreated'];
export type CreateInviteCommand = Schemas['CreateInviteCommand'];
export type InvitePreview = Schemas['InvitePreview'];
export type InviteAccepted = Schemas['InviteAcceptedView'];

export const listInvites = (options: CallOptions) => request<InvitePage>('/admin/invites', options);
export const createInvite = (body: CreateInviteCommand, options: CallOptions) =>
  request<InviteCreated>('/admin/invites', { ...options, method: 'POST', body });
export const revokeInvite = (inviteId: string, options: CallOptions) =>
  request<InviteView>(`/admin/invites/${encodeURIComponent(inviteId)}`, { ...options, method: 'DELETE' });
/** Công khai: token lấy từ phần `#` của link, gửi trong thân JSON (không bao giờ nằm trong URL). */
export const previewInvite = (token: string, signal?: AbortSignal) =>
  request<InvitePreview>('/auth/signup/invites/preview', { devUser: '', method: 'POST', body: { token }, signal });
/** Nhận lời mời bằng tài khoản Google vừa đăng nhập (cookie `cai_signup`); server đặt cookie phiên. */
export const acceptInvite = (token: string) =>
  request<InviteAccepted>('/auth/signup/invites/accept', { devUser: '', method: 'POST', body: { token } });

// --- Gói cai-bundle (ADR 030): xuất/nhập skill (Spec 160), Template và space (Spec 161); cần role.manage ---

export type TemplateImportPreview = Schemas['TemplateImportPreview'];
export type TemplateImportReceipt = Schemas['TemplateImportReceipt'];
export type BundleSpacePrefill = Schemas['BundleSpacePrefill'];
export type SkillImportPreview = Schemas['SkillImportPreview'];
export type SkillImportItem = Schemas['SkillImportItem'];
export type SkillImportReceipt = Schemas['SkillImportReceipt'];
// Lệnh áp đi trong field `options` (JSON) của multipart nên OpenAPI không có schema riêng; khớp
// `TemplateImportCommand` / `SkillImportCommand` ở backend/api/schemas/bundles.py.
export interface TemplateImportCommand {
  expected_bundle_digest: string;
  /** Version mới nhất lúc xem trước; null = Template mới. */
  expected_version?: number | null;
  as_template_id?: string | null;
  note?: string | null;
}
export interface SkillImportChoice {
  source_id: string;
  action: 'add' | 'overwrite' | 'rename' | 'skip';
  skill_id?: string | null;
  bind_agents?: string[];
}
export interface SkillImportCommand {
  expected_bundle_digest: string;
  expected_template_version: number;
  template_id?: string | null;
  note?: string | null;
  skills: SkillImportChoice[];
}

/** Tên file trong `Content-Disposition` (ưu tiên `filename*` UTF-8). */
function attachmentName(header: string | null, fallback: string): string {
  if (!header) return fallback;
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(header);
  if (encoded) {
    try { return decodeURIComponent(encoded[1]); } catch { /* dùng tên ASCII bên dưới */ }
  }
  const plain = /filename="([^"]+)"/i.exec(header);
  return plain ? plain[1] : fallback;
}

/** GET một file rồi để trình duyệt lưu; trả tên file đã lưu và header của response. */
async function saveDownload(path: string, query: RequestOptions['query'], fallback: string,
  options: CallOptions): Promise<{ name: string; headers: Headers }> {
  let response: Response;
  try {
    response = await fetch(buildUrl(path, query), { headers: identityHeaders(options.devUser), signal: options.signal });
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    throw new ApiError(0, { code: 'network_error', message: 'Không gọi được API.', retryable: true });
  }
  if (!response.ok) throw await errorFromResponse(response);
  const name = attachmentName(response.headers.get('Content-Disposition'), fallback);
  const url = URL.createObjectURL(await response.blob());
  try {
    const link = document.createElement('a');
    link.href = url;
    link.download = name;
    link.rel = 'noopener';
    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 0);
  }
  return { name, headers: response.headers };
}

/** GET một gói zip rồi để trình duyệt lưu file; trả tên file đã lưu. */
async function downloadBundle(path: string, query: RequestOptions['query'], fallback: string, options: CallOptions): Promise<string> {
  return (await saveDownload(path, query, fallback, options)).name;
}

/** POST multipart (`file` + field chữ) và đọc JSON; lệnh áp có `Idempotency-Key`, xem trước thì không. */
async function postBundle<T>(path: string, file: Blob, fileName: string, fields: Record<string, string | undefined>,
  options: CallOptions & { idempotent?: boolean }): Promise<T> {
  const form = new FormData();
  form.append('file', file, fileName);
  for (const [name, value] of Object.entries(fields)) if (value !== undefined) form.append(name, value);
  const headers: Record<string, string> = { Accept: 'application/json', ...identityHeaders(options.devUser) };
  if (options.idempotent) headers[IDEMPOTENCY_KEY_HEADER] = newIdempotencyKey();
  let response: Response;
  try {
    response = await fetch(buildUrl(path), { method: 'POST', headers, body: form, signal: options.signal });
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    throw new ApiError(0, { code: 'network_error', message: 'Không gọi được API.', retryable: true });
  }
  if (!response.ok) throw await errorFromResponse(response);
  return (await response.json()) as T;
}

/** Tải gói Template: Template org đang dùng, hoặc định nghĩa org sở hữu (`template_id`, `version`). */
export const downloadTemplateBundle = ({ template_id, version, ...options }: CallOptions & { template_id?: string; version?: number }) =>
  downloadBundle('/admin/template-config/export', { template_id, version }, `${template_id ?? 'template'}.zip`, options);
/** Tải gói skill (chuẩn Agent Skills) của Template org đang dùng hoặc `template_id`. */
export const downloadSkillBundle = (skillIds: string[], { template_id, ...options }: CallOptions & { template_id?: string }) =>
  downloadBundle('/admin/template-config/skills/export', { skill_ids: skillIds.join(','), template_id },
    `${skillIds.length === 1 ? skillIds[0] : 'skills'}.zip`, options);
/** Tải gói space: định nghĩa + tên; giá trị slot và người (không email) chỉ khi chọn. */
export const downloadSpaceBundle = (orgId: string, include: { slotValues: boolean; people: boolean }, options: CallOptions) =>
  downloadBundle(`/admin/spaces/${encodeURIComponent(orgId)}/export`, {
    include_slot_values: include.slotValues ? 'true' : undefined, include_people: include.people ? 'true' : undefined,
  }, `${orgId}.zip`, options);

// --- Dữ liệu của tổ chức (Spec 113): bản xuất toàn bộ tenant; chỉ chủ org gốc (`role.manage`), từ space → 403 ---
export type OrgExportView = Schemas['OrgExportView'];
export type OrgExportsView = Schemas['OrgExportsView'];
export type OrgExportStatus = OrgExportView['status'];
/** 20 bản xuất gần nhất; FE dùng 200/403 của route này để hiện/ẩn mục "Dữ liệu". */
export const listOrgExports = (options: CallOptions) => request<OrgExportsView>('/org/exports', options);
/** Xếp hàng một bản xuất; đã có bản đang làm → 409 `export_in_progress`. */
export const requestOrgExport = (options: CallOptions) =>
  request<Schemas['OrgExportReceipt']>('/org/exports', { ...options, method: 'POST' });
export const downloadOrgExport = (exportId: string, options: CallOptions) =>
  downloadBundle(`/org/exports/${encodeURIComponent(exportId)}/download`, undefined, `cai-export-${exportId}.zip`, options);

// Spec 113 §3: lịch xóa tổ chức (cả tenant), ân hạn `grace_days` ngày; cùng cổng `role.manage` ở org gốc.
export type OrgDeletionView = Schemas['OrgDeletionView'];
/** Lịch xóa hiện hành; FE dùng 200/403 của route này để hiện/ẩn mục "Dữ liệu". */
export const getOrgDeletion = (options: CallOptions) => request<OrgDeletionView>('/org/deletion', options);
/** Lên lịch xóa; tên không khớp → 422 `confirm_name_mismatch`, đã có lịch → 409 `deletion_scheduled`. */
export const scheduleOrgDeletion = (confirmOrgName: string, options: CallOptions) =>
  request<OrgDeletionView>('/org/deletion', { ...options, method: 'POST', body: { confirm_org_name: confirmOrgName } });
/** Hủy lịch trong ân hạn; không có lịch → 409 `no_deletion_scheduled`, đang xóa → 409 `deletion_in_progress`. */
export const cancelOrgDeletion = (options: CallOptions) => request<void>('/org/deletion', { ...options, method: 'DELETE' });

/** Spec 113 §5: tải audit theo bộ lọc của tab Audit; `truncated` khi chạm trần 100 000 dòng (`X-CAI-Truncated`). */
export async function downloadAdminAudit(format: 'csv' | 'jsonl', query: AdminQuery,
  options: CallOptions): Promise<{ name: string; truncated: boolean }> {
  const filters = Object.fromEntries(Object.entries(query).filter(([, value]) => value !== '' && value !== undefined));
  const { name, headers } = await saveDownload('/admin/audit/export', { ...filters, format }, `cai-audit.${format}`, options);
  return { name, truncated: headers.get('X-CAI-Truncated') === 'true' };
}

export const previewTemplateImport = (file: File, asTemplateId: string | undefined, options: CallOptions) =>
  postBundle<TemplateImportPreview>('/admin/template-config/import/preview', file, file.name, { as_template_id: asTemplateId }, options);
export const importTemplateBundle = (file: File, command: TemplateImportCommand, options: CallOptions) =>
  postBundle<TemplateImportReceipt>('/admin/template-config/import', file, file.name, { options: JSON.stringify(command) },
    { ...options, idempotent: true });
export const previewSkillImport = (file: File, templateId: string | undefined, options: CallOptions) =>
  postBundle<SkillImportPreview>('/admin/template-config/skills/import/preview', file, file.name, { template_id: templateId }, options);
export const importSkillBundle = (file: File, command: SkillImportCommand, options: CallOptions) =>
  postBundle<SkillImportReceipt>('/admin/template-config/skills/import', file, file.name, { options: JSON.stringify(command) },
    { ...options, idempotent: true });

// --- Thư viện Template (Spec 162): danh mục của deployment + Template org gốc giữ; cần role.manage ở org gốc ---
export type LibraryView = Schemas['LibraryView'];
export type CatalogCard = Schemas['CatalogCard'];
export type OrgTemplateCard = Schemas['OrgTemplateCard'];
export type CatalogDetail = Schemas['CatalogDetail'];
export type OrgTemplateDetail = Schemas['OrgTemplateDetail'];
export type LibraryAddCommand = Schemas['LibraryAddCommand'];
export type LibraryAddReceipt = Schemas['LibraryAddReceipt'];
export type LibraryCategory = CatalogCard['category'];

export const getLibrary = (options: CallOptions) => request<LibraryView>('/admin/library', options);
export const getCatalogEntry = (entryId: string, options: CallOptions) =>
  request<CatalogDetail>(`/admin/library/catalog/${encodeURIComponent(entryId)}`, options);
export const getLibraryTemplate = (templateId: string, options: CallOptions) =>
  request<OrgTemplateDetail>(`/admin/library/templates/${encodeURIComponent(templateId)}`, options);
/** Xem trước thêm vào org: cùng hình với xem trước nhập gói (`bundle_digest` = digest định nghĩa, gửi lại khi thêm). */
export const previewLibraryAdd = (entryId: string, asTemplateId: string | undefined, options: CallOptions) =>
  request<TemplateImportPreview>(`/admin/library/catalog/${encodeURIComponent(entryId)}/preview`, {
    ...options, method: 'POST', body: asTemplateId ? { as_template_id: asTemplateId } : {},
  });
export const addLibraryTemplate = (entryId: string, body: LibraryAddCommand, options: CallOptions) =>
  request<LibraryAddReceipt>(`/admin/library/catalog/${encodeURIComponent(entryId)}/add`, {
    ...options, method: 'POST', body,
  });

// --- Spaces (Spec 087 §6): org con của org gốc; mọi route cần space.manage ở org gốc ---

export type SpacesView = Schemas['SpacesView'];
export type SpaceView = Schemas['SpaceView'];
export type SpaceTemplateOption = Schemas['SpaceTemplateOption'];
export type SpaceMemberInput = Schemas['SpaceMemberInput'];
export type OpenSpaceCommand = Schemas['OpenSpaceCommand'];
export type UpdateSpaceCommand = Schemas['UpdateSpaceCommand'];
export type SpaceReceipt = Schemas['SpaceReceipt'];

/** Space của org gốc (cấu hình + số đếm, không có nội dung) và lựa chọn cho form mở space. */
export const getSpaces = (options: CallOptions) => request<SpacesView>('/admin/spaces', options);
export const openSpace = (body: OpenSpaceCommand, options: CallOptions) =>
  request<SpaceReceipt>('/admin/spaces', { ...options, method: 'POST', body });
/** Đổi tên, trạng thái, version định nghĩa hoặc giá trị slot. */
export const updateSpace = (orgId: string, body: UpdateSpaceCommand, options: CallOptions) =>
  request<SpaceReceipt>(`/admin/spaces/${encodeURIComponent(orgId)}`, { ...options, method: 'PATCH', body });
/** Thay toàn bộ người của space. */
export const putSpaceMembers = (orgId: string, members: SpaceMemberInput[], expectedTemplateVersion: number, options: CallOptions) =>
  request<SpaceReceipt>(`/admin/spaces/${encodeURIComponent(orgId)}/members`, {
    ...options, method: 'PUT', body: { members, expected_template_version: expectedTemplateVersion },
  });

// --- Yêu cầu sửa Template (Spec 058): người không có quyền ghi gửi yêu cầu; admin duyệt qua route decision chung ---

export type TemplateChangeView = Schemas['TemplateChangeView'];
export type TemplateChangeList = Schemas['TemplateChangeList'];
export type TemplateChangeStatus = TemplateChangeView['status'];
export type TemplateChangeOperation = TemplateChangeView['operation'];
export type CreateTemplateChangeCommand = Schemas['CreateTemplateChangeCommand'];
export type TemplateChangeReceipt = Schemas['TemplateChangeReceipt'];

export const listTemplateChanges = (options: CallOptions & { status?: TemplateChangeStatus }) =>
  request<TemplateChangeList>('/template-changes', { ...options, query: { status: options.status } });
/** Người gửi ẩn/bỏ ẩn yêu cầu đã xử lý khỏi "Yêu cầu của tôi" (Spec 058 §12); không xóa, admin vẫn thấy. */
export const dismissTemplateChange = (proposalId: string, options: CallOptions) =>
  request<void>(`/template-changes/${encodeURIComponent(proposalId)}/dismissal`, { ...options, method: 'PUT' });
export const restoreTemplateChange = (proposalId: string, options: CallOptions) =>
  request<void>(`/template-changes/${encodeURIComponent(proposalId)}/dismissal`, { ...options, method: 'DELETE' });
export const createTemplateChange = (body: CreateTemplateChangeCommand, options: CallOptions) =>
  request<TemplateChangeReceipt>('/template-changes', { ...options, method: 'POST', body });

// --- Ticket (Spec 065): người gửi thấy ticket của mình; `ticket.manage` thấy mọi ticket, đổi trạng thái ---

export type TicketList = Schemas['TicketList'];
export type TicketSummaryView = Schemas['TicketSummaryView'];
export type TicketView = Schemas['TicketView'];
export type TicketCommentView = Schemas['TicketCommentView'];
export type TicketType = TicketView['type'];
export type TicketStatus = TicketView['status'];
export type CreateTicketCommand = Schemas['CreateTicketCommand'];
export type TemplateUpdateView = Schemas['TemplateUpdateView'];

export const listTickets = (options: CallOptions & { status?: TicketStatus; q?: string }) =>
  request<TicketList>('/tickets', { ...options, query: { status: options.status, q: options.q || undefined } });
export const getTicket = (number: number, options: CallOptions) =>
  request<TicketView>(`/tickets/${number}`, options);
export const createTicket = (body: CreateTicketCommand, options: CallOptions) =>
  request<TicketView>('/tickets', { ...options, method: 'POST', body });
export const commentTicket = (number: number, text: string, options: CallOptions) =>
  request<TicketView>(`/tickets/${number}/comments`, { ...options, method: 'POST', body: { text } });
export const setTicketStatus = (number: number, status: TicketStatus, options: CallOptions) =>
  request<TicketView>(`/tickets/${number}/status`, { ...options, method: 'PUT', body: { status } });


// --- Đăng nhập bằng Google (Spec 057 §1, §7): route công khai / theo cookie phiên; `devUser: ''` = không gửi X-Dev-User ---

/** `GET /auth/config`: nút Google hiện khi `google_enabled`; bộ chọn người mẫu chỉ khi `dev_identity_enabled`. */
export interface AuthConfigView {
  google_enabled: boolean;
  dev_identity_enabled: boolean;
  /** Spec 140 §7: link trang trạng thái / trung tâm trợ giúp ngoài của deployment (null = chưa cấu hình). */
  status_page_url?: string | null;
  help_center_url?: string | null;
}
/** `GET /auth/me`: principal của phiên hiện hành; `auth_method = google` khi đi bằng cookie `cai_session`. */
export interface AuthMeView {
  principal_id: string;
  org_id: string;
  display_name: string;
  auth_method: AuthMethod;
  /** Email Google đã liên kết với người này (Spec 057 §2), null nếu chưa có. */
  google_email: string | null;
}

/** URL bắt đầu đăng nhập Google (server 302 sang accounts.google.com); `next` chỉ là đường dẫn nội bộ của web. */
export function googleSignInUrl(next: string): string {
  return `${API_V1_PREFIX}/auth/google/start?${new URLSearchParams({ next })}`;
}

export const getAuthConfig = (signal?: AbortSignal) => request<AuthConfigView>('/auth/config', { devUser: '', signal });

export type DevPersonaOrg = Schemas['DevPersonaOrgView'];
/** Người mẫu theo org gốc (lấy từ DB) cho màn đăng nhập; chỉ có khi dev identity bật, tắt thì 404. */
export const getDevPersonas = (signal?: AbortSignal, demoAccess?: string) =>
  request<Schemas['DevPersonasView']>('/auth/dev-personas', {
    devUser: '', signal, headers: demoAccess ? { 'X-CAI-Demo-Access': demoAccess } : undefined,
  });

/**
 * Phiên hiện hành theo cookie (không gửi `X-Dev-User` để người mẫu không bị nhận nhầm là phiên). Chấp nhận cả tên
 * field `principal`/`org` phòng contract đặt tên khác — chuẩn hóa về `AuthMeView`.
 */
export async function getAuthMe(signal?: AbortSignal): Promise<AuthMeView> {
  const raw = await request<Partial<AuthMeView> & { principal?: string; org?: string }>('/auth/me', { devUser: '', signal });
  const principal = raw.principal_id ?? raw.principal ?? '';
  return {
    principal_id: principal,
    org_id: raw.org_id ?? raw.org ?? '',
    display_name: raw.display_name || principal,
    auth_method: raw.auth_method === 'google' ? 'google' : 'dev',
    google_email: raw.google_email ?? null,
  };
}

export type OrgMembership = Schemas['OrgMembershipView'];
/** Org người dùng là thành viên (org gốc trước) cho bộ chuyển org (Spec 087 §7). */
export const getMemberships = (devUser: string, signal?: AbortSignal) =>
  request<Schemas['AuthMembershipsView']>('/auth/memberships', { devUser, signal });

/** Thu hồi phiên Google ở server và xóa cookie. */
export const logoutSession = () => request<unknown>('/auth/logout', { devUser: '', method: 'POST', body: {} });

// --- Phiên đăng nhập của chính mình (Spec 112 §3–§4, hợp đồng Spec 140 §9): thiết bị, lần dùng cuối, đăng xuất từ xa ---
export type SessionView = Schemas['SessionView'];
export const listMySessions = (options: CallOptions) => request<Schemas['SessionsView']>('/me/sessions', options);
/** Đăng xuất một phiên của mình; phiên hiện tại thì server xóa luôn cookie. 404 `session_not_found` = đã hết hiệu lực. */
export const revokeMySession = (sessionId: string, options: CallOptions) =>
  request<unknown>(`/me/sessions/${encodeURIComponent(sessionId)}`, { ...options, method: 'DELETE' });
/** Đăng xuất mọi thiết bị khác, giữ phiên hiện tại; trả số phiên đã thu hồi. */
export const revokeMyOtherSessions = (options: CallOptions) =>
  request<Schemas['RevokeOtherSessionsReceipt']>('/me/sessions/revoke-others', { ...options, method: 'POST', body: {} });

// --- Tự đăng ký org (Spec 098): theo cookie `cai_signup` do callback Google đặt; không gửi X-Dev-User ---
export type SignupView = Schemas['SignupView'];
export type SignupOrgCreated = Schemas['SignupOrgCreated'];
export type SignupTemplate = Schemas['SignupTemplate'];

/** Tài khoản Google chưa thuộc org nào: email, tên gợi ý, hôm nay còn suất tạo tổ chức không. 401 = cookie hết hạn/không có. */
export const getSignup = (signal?: AbortSignal) => request<SignupView>('/auth/signup', { devUser: '', signal });

/** Tạo org mới (người gửi là admin); server đặt cookie phiên, `next` là nơi trình duyệt đi tiếp (có thể là URL của Google). */
export const createSignupOrg = (body: Schemas['CreateSignupOrgCommand']) =>
  request<SignupOrgCreated>('/auth/signup/orgs', { devUser: '', method: 'POST', body });

// --- Workspace và artifact của chính người dùng (Spec 068, tên theo Spec 084): bố cục, artifact, state — lưu ở server ---
export type WorkspaceView = Schemas['WorkspaceView'];
export type WorkspaceLayoutView = Schemas['WorkspaceLayoutView'];
export type WorkspaceLayoutItem = Schemas['LayoutItem'];
export type ArtifactView = Schemas['ArtifactView'];
export type TemplateArtifactView = Schemas['TemplateArtifactView'];
export type ArtifactStateView = Schemas['ArtifactStateView'];
export type ArtifactCreatedView = Schemas['ArtifactCreatedView'];
export type ArtifactDataView = Schemas['ArtifactDataView'];
export type ArtifactDataError = Schemas['ArtifactDataError'];

const WORKSPACE = '/me/workspace';
const ARTIFACTS = '/me/artifacts';

/** Không kèm HTML; HTML của artifact lấy qua `fetchArtifactContent`. */
export const getWorkspace = (options: CallOptions) => request<WorkspaceView>(WORKSPACE, options);

/** Lưu đè bố cục; lệch version → 409 `version_conflict`, bố cục hiện hành ở `error.details.current`. */
export const saveWorkspaceLayout = (body: Schemas['WorkspaceLayoutCommand'], options: CallOptions) =>
  request<WorkspaceLayoutView>(`${WORKSPACE}/layout`, { ...options, method: 'PUT', body });

/** Lưu artifact từ file `.artifact.html` của hội thoại (server đọc file theo quyền của người gọi; không gửi HTML). */
export const createArtifact = (body: Schemas['CreateArtifactCommand'], options: CallOptions) =>
  request<ArtifactCreatedView>(ARTIFACTS, { ...options, method: 'POST', body });

/** "Dựng lại": version mới của artifact từ file artifact mới. */
export const addArtifactVersion = (artifactId: string, body: Schemas['ArtifactVersionCommand'], options: CallOptions) =>
  request<Schemas['ArtifactChangedView']>(`${ARTIFACTS}/${encodeURIComponent(artifactId)}/versions`,
    { ...options, method: 'POST', body });

export const patchArtifact = (artifactId: string, body: Schemas['PatchArtifactCommand'], options: CallOptions) =>
  request<Schemas['ArtifactChangedView']>(`${ARTIFACTS}/${encodeURIComponent(artifactId)}`,
    { ...options, method: 'PATCH', body });

/** Lưu state của artifact; 409 (`version_conflict` / `artifact_version_conflict`) kèm state hiện hành ở `error.details.current`. */
export const saveArtifactState = (ref: string, body: Schemas['ArtifactStateCommand'], options: CallOptions) =>
  request<ArtifactStateView>(`${ARTIFACTS}/${encodeURIComponent(ref)}/state`, { ...options, method: 'PUT', body });

/** Số liệu mới nhất của người xem cho artifact (Spec 068 §7): snapshot của lần làm mới gần nhất; chưa có thì số đầu ở header
 * của artifact cá nhân, hoặc `data: null` (artifact Template chưa làm mới lần nào). */
export const getArtifactData = (ref: string, options: CallOptions) =>
  request<ArtifactDataView>(`${ARTIFACTS}/${encodeURIComponent(ref)}/data`, options);

/** "Làm mới": platform gọi lại các tool đọc đã lưu của artifact theo quyền của người xem (không gọi model). Nguồn lỗi nằm ở
 * `errors` của kết quả; 422 `artifact_not_refreshable` artifact không có nguồn; 429 `refresh_too_soon` kèm `error.details.retry_after`. */
export const refreshArtifact = (ref: string, options: CallOptions) =>
  request<ArtifactDataView>(`${ARTIFACTS}/${encodeURIComponent(ref)}/refresh`, { ...options, method: 'POST' });

/** HTML của version hiện hành (đoạn nội dung, đã bỏ dòng đầu); chỉ render qua HtmlCard (iframe sandbox). */
export async function fetchArtifactContent(ref: string, options: CallOptions): Promise<string> {
  let response: Response;
  try {
    response = await fetch(buildUrl(`${ARTIFACTS}/${encodeURIComponent(ref)}/content`), {
      headers: { Accept: 'text/html', ...identityHeaders(options.devUser) },
      signal: options.signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    throw new ApiError(0, { code: 'network_error', message: 'Không gọi được API.', retryable: true });
  }
  if (!response.ok) throw await errorFromResponse(response);
  return response.text();
}

// --- Máy tính của agent (Spec 171, Spec 172): phiên, live view, đăng nhập riêng, mật khẩu đã lưu, chính sách mạng ---
export type ComputerSessionView = Schemas['ComputerSessionView'];
export type ComputerActionView = Schemas['ComputerActionView'];
export type ComputerStepView = Schemas['ComputerStepView'];
export type LiveTicketView = Schemas['LiveTicketView'];
export type SignInFieldsView = Schemas['SignInFieldsView'];
export type SignInFieldView = Schemas['SignInFieldView'];
export type SavedLoginView = Schemas['SavedLoginView'];
export type SignInReceipt = Schemas['SignInReceipt'];
export type ResetReceipt = Schemas['ResetReceipt'];
export type NetworkPolicyView = Schemas['NetworkPolicyView'];
export type NetworkPolicyCommand = Schemas['NetworkPolicyCommand'];
/** `values` là map `field_id` (`f_<số>`) → giá trị; openapi-typescript 6.7 không đọc `patternProperties` (sinh ra
 * `Record<string, never>`), nên khai lại kiểu của riêng field này. Server vẫn kiểm mẫu khoá và độ dài. */
export type SignInCommand = Omit<Schemas['SignInCommand'], 'values'> & { values: Record<string, string> };

const COMPUTER = '/computer';
const computerSession = (sessionId: string) => `${COMPUTER}/sessions/${encodeURIComponent(sessionId)}`;

/** Phiên đang sống: của chính mình (`mine`), hoặc của cả org (`org`, admin; 403 với người khác). */
export const listComputerSessions = (options: CallOptions & { scope?: 'mine' | 'org' }) =>
  request<Schemas['ComputerSessionsView']>(`${COMPUTER}/sessions`, { ...options, query: { scope: options.scope } });

export const getComputerSession = (sessionId: string, options: CallOptions) =>
  request<ComputerSessionView>(computerSession(sessionId), options);

/** Tiếp quản (`take`) hoặc trả quyền (`return`); gọi lại khi đã ở trạng thái đó không đổi gì. */
export const controlComputerSession = (sessionId: string, action: 'take' | 'return', options: CallOptions) =>
  request<ComputerSessionView>(`${computerSession(sessionId)}/control`, { ...options, method: 'POST', body: { action } });

/** Kết thúc phiên: hồ sơ (cookie, đăng nhập của trang) được giữ cho lần sau. */
export const endComputerSession = (sessionId: string, options: CallOptions) =>
  request<Schemas['EndSessionReceipt']>(`${computerSession(sessionId)}/end`, { ...options, method: 'POST', body: {} });

/** Trace của phiên theo `seq` tăng dần; `afterSeq` để đọc tiếp phần mới. */
export const listComputerActions = (sessionId: string, options: CallOptions & { afterSeq?: number; limit?: number }) =>
  request<Schemas['ComputerActionsView']>(`${computerSession(sessionId)}/actions`,
    { ...options, query: { after_seq: options.afterSeq, limit: options.limit } });

/** Ảnh chụp sau một bước của trace (JPEG; ô mật khẩu đã che). */
export async function fetchComputerScreenshot(actionId: string, options: CallOptions): Promise<Blob> {
  let response: Response;
  try {
    response = await fetch(buildUrl(`${COMPUTER}/actions/${encodeURIComponent(actionId)}/screenshot`), {
      headers: identityHeaders(options.devUser),
      signal: options.signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    throw new ApiError(0, { code: 'network_error', message: 'Không gọi được API.', retryable: true });
  }
  if (!response.ok) throw await errorFromResponse(response);
  return response.blob();
}

/** Vé một phút cho websocket live view (`path?ticket=`); websocket không mang header danh tính nên quyền nằm ở vé. */
export const createComputerLiveTicket = (sessionId: string, options: CallOptions) =>
  request<LiveTicketView>(`${computerSession(sessionId)}/live-ticket`, { ...options, method: 'POST', body: {} });

/** Ô đăng nhập trên trang đang mở (nhãn + loại, không có giá trị) và mật khẩu đã lưu cho đúng origin. */
export const readComputerSignInFields = (sessionId: string, options: CallOptions) =>
  request<SignInFieldsView>(`${computerSession(sessionId)}/sign-in/fields`, { ...options, method: 'POST', body: {} });

/** Gõ giá trị vào từng ô của trang (không qua model). Trang đã sang origin khác → 409 `page_changed`, không gõ gì. */
export const submitComputerSignIn = (sessionId: string, body: SignInCommand, options: CallOptions) =>
  request<SignInReceipt>(`${computerSession(sessionId)}/sign-in`, { ...options, method: 'POST', body });

/** Dùng mật khẩu đã lưu mà người vừa chọn (cùng agent, cùng origin với trang). */
export const signInWithSavedLogin = (sessionId: string, body: Schemas['SavedSignInCommand'], options: CallOptions) =>
  request<SignInReceipt>(`${computerSession(sessionId)}/sign-in/saved`, { ...options, method: 'POST', body });

export const listComputerSavedLogins = (options: CallOptions) =>
  request<Schemas['SavedLoginsView']>(`${COMPUTER}/saved-logins`, options);

export const deleteComputerSavedLogin = (loginId: string, options: CallOptions) =>
  request<Schemas['DeletedReceipt']>(`${COMPUTER}/saved-logins/${encodeURIComponent(loginId)}`,
    { ...options, method: 'DELETE' });

/** Đặt lại máy tính của một agent cho chính mình: kết thúc phiên, xoá hồ sơ; `logins` xoá cả mật khẩu đã lưu. */
export const resetComputer = (agentId: string, body: Schemas['ResetCommand'], options: CallOptions) =>
  request<ResetReceipt>(`${COMPUTER}/agents/${encodeURIComponent(agentId)}/reset`, { ...options, method: 'POST', body });

/** Chính sách mạng của org (admin; 403 với người khác — mục Cài đặt dùng làm probe quyền). */
export const getComputerPolicy = (options: CallOptions) => request<NetworkPolicyView>(`${COMPUTER}/policy`, options);

/** Ghi đè chính sách; lệch `expected_version` → 409 `version_conflict`, mẫu sai → 422 `invalid_policy`. */
export const saveComputerPolicy = (body: NetworkPolicyCommand, options: CallOptions) =>
  request<NetworkPolicyView>(`${COMPUTER}/policy`, { ...options, method: 'PUT', body });

/** Admin đặt lại máy tính của một agent: một người (`principal_id`) hoặc mọi người dùng agent đó trong org. */
export const adminResetComputer = (body: Schemas['AdminResetCommand'], options: CallOptions) =>
  request<ResetReceipt>(`${COMPUTER}/admin/reset`, { ...options, method: 'POST', body });

// --- Máy của chính người dùng (Spec 173): helper `cai-helper` chạy trình duyệt của agent trên máy người ---

export type ComputerDeviceView = Schemas['ComputerDeviceView'];
export type DevicePairingView = Schemas['DevicePairingView'];
export type DeviceSiteView = Schemas['DeviceSiteView'];
export type ConversationDeviceView = Schemas['ConversationDeviceView'];
const computerDevice = (deviceId: string) => `${COMPUTER}/devices/${encodeURIComponent(deviceId)}`;

/** Máy đã ghép của chính mình (`mine`) hoặc của cả org (`org`, admin; 403 với người khác). */
export const listComputerDevices = (options: CallOptions & { scope?: 'mine' | 'org' }) =>
  request<Schemas['ComputerDevicesView']>(`${COMPUTER}/devices`, { ...options, query: { scope: options.scope } });

/** Mã ghép một lần (10 phút) cho `cai-helper pair`; mã cũ chưa dùng của mình bị huỷ. */
export const createComputerDevicePairing = (options: CallOptions) =>
  request<DevicePairingView>(`${COMPUTER}/devices/pairings`, { ...options, method: 'POST', body: {} });

export const renameComputerDevice = (deviceId: string, name: string, options: CallOptions) =>
  request<ComputerDeviceView>(computerDevice(deviceId), { ...options, method: 'PATCH', body: { name } });

/** Ngắt máy: helper bị đóng kết nối và xoá token cùng hồ sơ trình duyệt trên máy đó. */
export const revokeComputerDevice = (deviceId: string, options: CallOptions) =>
  request<Schemas['DeviceRevokedReceipt']>(computerDevice(deviceId), { ...options, method: 'DELETE' });

export const listComputerDeviceSites = (deviceId: string, options: CallOptions) =>
  request<Schemas['DeviceSitesView']>(`${computerDevice(deviceId)}/sites`, options);

/** "Luôn cho phép site này trên máy này" (ô trên thẻ duyệt `device_site`). */
export const addComputerDeviceSite = (deviceId: string, site: string, options: CallOptions) =>
  request<Schemas['DeviceSiteReceipt']>(`${computerDevice(deviceId)}/sites`, { ...options, method: 'POST', body: { site } });

export const removeComputerDeviceSite = (deviceId: string, site: string, options: CallOptions) =>
  request<Schemas['DeviceSiteReceipt']>(`${computerDevice(deviceId)}/sites/${encodeURIComponent(site)}`,
    { ...options, method: 'DELETE' });

/** Máy agent dùng cho trình duyệt trong hội thoại (`device` null = máy cloud) và các máy của mình để chọn. */
export const getConversationComputerDevice = (conversationId: string, options: CallOptions) =>
  request<ConversationDeviceView>(`${COMPUTER}/conversations/${encodeURIComponent(conversationId)}/device`, options);

/** Chọn máy của mình (`deviceId`) hoặc máy cloud (`null`) cho hội thoại; phiên mới của agent theo lựa chọn. */
export const selectConversationComputerDevice = (conversationId: string, deviceId: string | null, options: CallOptions) =>
  request<ConversationDeviceView>(`${COMPUTER}/conversations/${encodeURIComponent(conversationId)}/device`,
    { ...options, method: 'PUT', body: { device_id: deviceId } });

/** `cai-helper.pyz` (zipapp Python 3.12+) để tải về máy. */
export async function downloadComputerHelper(options: CallOptions): Promise<Blob> {
  let response: Response;
  try {
    response = await fetch(buildUrl(`${COMPUTER}/helper/download`), {
      headers: identityHeaders(options.devUser),
      signal: options.signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    throw new ApiError(0, { code: 'network_error', message: 'Không gọi được API.', retryable: true });
  }
  if (!response.ok) throw await errorFromResponse(response);
  return response.blob();
}

// --- Quy tắc duyệt (Spec 167) ---

export type ApprovalRulesView = Schemas['ApprovalRulesView'];
export type ApprovalRuleView = Schemas['ApprovalRuleView'];
export type ApprovalAppView = Schemas['ApprovalAppView'];
export type ApprovalRuleBehavior = Schemas['ApprovalRuleView']['behavior'];
export type ApprovalAppLevel = Schemas['ApprovalAppView']['level'];
export type CreateApprovalRuleBody = Schemas['CreateApprovalRuleCommand'];
export type RuleOfferBlocked = NonNullable<ApprovalView['rule_offer_blocked']>;

export const getApprovalRules = (options: CallOptions) => request<ApprovalRulesView>('/approval-rules', options);
/** Quy tắc của mình (`scope: own`) hoặc của tổ chức (`scope: org`, người quản trị). */
export const createApprovalRule = (body: CreateApprovalRuleBody, options: CallOptions) =>
  request<ApprovalRuleView>('/approval-rules', { ...options, method: 'POST', body });
export const updateApprovalRule = (ruleId: string, body: Schemas['UpdateApprovalRuleCommand'], options: CallOptions) =>
  request<ApprovalRuleView>(`/approval-rules/${encodeURIComponent(ruleId)}`, { ...options, method: 'PUT', body });
export const deleteApprovalRule = (ruleId: string, options: CallOptions) =>
  request<void>(`/approval-rules/${encodeURIComponent(ruleId)}`, { ...options, method: 'DELETE' });
export const setApprovalAppLevel = (connectorId: string, body: Schemas['SetAppLevelCommand'], options: CallOptions) =>
  request<ApprovalAppView>(`/approval-rules/apps/${encodeURIComponent(connectorId)}`, { ...options, method: 'PUT', body });
export const updateApprovalSettings = (body: Schemas['UpdateApprovalSettingsCommand'], options: CallOptions) =>
  request<Schemas['ApprovalSettingsView']>('/approval-rules/org-settings', { ...options, method: 'PUT', body });
