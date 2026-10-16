import { useSyncExternalStore } from 'react';
import {
  cancelRequest, cancelWaitingRequest, createConversation, listMessages, listRequests, pauseRequest, postMessage, type Message,
} from '../../../api/client';
import i18n from '../../../i18n';
import { isArtifactAttachment } from './ArtifactAttachment';

/**
 * Dựng artifact từ prompt bằng agent thật (Spec 068, một đường duy nhất — không có lượt model soạn thẻ riêng):
 * 1. `startArtifactRun`: mở hội thoại riêng với agent dựng và gửi prompt như một request bình thường — agent lấy dữ liệu qua
 *    tool với quyền của người dùng, có audit, có duyệt như mọi request, rồi dựng thẻ bằng tool `artifact_render` (skill
 *    `rendering-artifacts`).
 * 2. `checkArtifactRun`: đọc lại tin của hội thoại; kết quả cuối của run gốc sau tin prompt có file `.artifact.html` → workspace
 *    ghim file đó (`POST /me/artifacts`, hoặc version mới khi "Dựng lại"); kết quả không có thẻ → báo rõ và cho
 *    mở hội thoại; agent hỏi lại hoặc xin duyệt → cần người dùng mở hội thoại.
 *
 * Việc đang dựng chỉ giữ trong bộ nhớ của trang (`pendingRuns`, còn khi chuyển trang trong app); tải lại trang thì việc vẫn
 * chạy trong hội thoại và thẻ ghim được từ đó.
 *
 * "Dựng lại" (Spec 068 §8.4) giữ bố cục: câu hỏi kèm `file_id` file thẻ của version hiện hành (`rebuildPrompt`) để agent đọc thẻ
 * cũ bằng `files_read`, giữ nguyên bố cục và cách trình bày, chỉ thay số liệu; thẻ dựng từ thẻ Template thì gọi lại
 * `artifact_render` với đúng `artifact_key`.
 */

/**
 * Câu "Dựng lại" thẻ (Spec 068 §8.4). Có `fileId` (file thẻ của version hiện hành): agent đọc thẻ cũ bằng `files_read`, giữ
 * nguyên bố cục, các phần và cách trình bày, chỉ thay số liệu; không có (file nguồn đã bị xoá) thì dựng như câu cũ. Thẻ có
 * `artifactKey` (dựng từ thẻ Template) thì nêu đúng key để agent gọi lại `artifact_render` với key đó; chưa biết key (web không
 * thấy dòng đầu file của thẻ đã ghim) thì dặn agent lấy key ở dòng đầu file đã đọc. `prompt`: câu người dùng gõ lúc tạo thẻ.
 */
export function rebuildPrompt(input: { title: string; fileId?: string | null; artifactKey?: string | null; prompt?: string | null }): string {
  const { title, fileId, artifactKey, prompt } = input;
  const parts = [fileId ? i18n.t('intelligentWs.rebuildPrompt', { title, fileId }) : i18n.t('intelligentWs.rebuildNoFile', { title })];
  if (fileId) parts.push(artifactKey ? i18n.t('intelligentWs.rebuildKey', { artifactKey }) : i18n.t('intelligentWs.rebuildKeyHint'));
  if (prompt?.trim()) parts.push(i18n.t('intelligentWs.rebuildOriginal', { prompt: prompt.trim() }));
  return parts.join(' ');
}

/** Nhắc agent dựng artifact, vì người dùng sẽ đặt nó lên workspace thành widget. */
function agentPrompt(prompt: string): string {
  return `${prompt}\n\n(Người dùng tạo artifact cho workspace: dựng một artifact bằng artifact_render theo skill rendering-artifacts; `
    + 'trả lời ngắn gọn các con số chính kèm đơn vị, so sánh nếu có, và việc cần làm tiếp nếu có.)';
}

export async function startArtifactRun(prompt: string, agentId: string, devUser: string) {
  const conversation = await createConversation(agentId, { devUser });
  return askAgain(conversation.conversation_id, prompt, agentId, devUser);
}

/**
 * Gửi lại prompt trong hội thoại của widget ("Dựng lại"): agent chạy lại với dữ liệu mới nhất. Luôn @ agent (`mentions`):
 * ở phòng, tin không nhắc agent chỉ là tin giữa người, không tạo request (Spec 055 §4); hội thoại riêng thì như
 * `target_agent_id`. Có `agentName` thì chữ mở đầu bằng "@<tên>" như tin gõ ở ô soạn, để người trong phòng thấy tin hỏi ai.
 * Backend không tạo request (không có `request_id`) → báo lỗi ngay thay vì chờ mãi.
 */
export async function askAgain(conversationId: string, prompt: string, agentId: string, devUser: string,
  agentName?: string) {
  const text = agentName ? `@${agentName} ${agentPrompt(prompt)}` : agentPrompt(prompt);
  const accepted = await postMessage(conversationId,
    { text, target_agent_id: agentId, mentions: [`agent:${agentId}`] }, { devUser });
  if (!accepted.request_id) throw new Error(i18n.t('intelligentWs.run.notDelivered'));
  return { conversationId, askedMessageId: accepted.message_id, requestId: accepted.request_id };
}

/**
 * Huỷ việc dựng thẻ (người dùng không muốn tạo nữa). Platform không huỷ cứng request đang chạy, nên theo trạng thái:
 * đang xếp hàng → hủy; agent đang chờ người (hỏi lại/xin duyệt) → hủy cả cây run; đang chạy → tạm dừng ở điểm an toàn kế
 * tiếp (Spec 045, phần đã làm vẫn ở hội thoại). Request đã kết thúc thì không cần làm gì.
 */
export async function abortArtifactRun(run: PendingRun, devUser: string): Promise<void> {
  if (!run.conversationId || !run.requestId) return;
  const page = await listRequests(run.conversationId, { devUser });
  const current = page.items.find((item) => item.request_id === run.requestId);
  if (!current || ['finished', 'cancelled', 'failed'].includes(current.status)) return;
  if (current.status === 'queued') {
    await cancelRequest(current.request_id, current.version, { devUser });
  } else if (run.status === 'needs_you') {
    await cancelWaitingRequest(current.request_id, current.version, { devUser });
  } else if (!current.pause_state) {
    await pauseRequest(current.request_id, current.version, { devUser });
  }
}

export type RunCheck =
  | { state: 'running' }
  | { state: 'needs_you' }
  /** `artifactFileId`: file `.artifact.html` agent dựng bằng `artifact_render`, đính kèm kết quả; không có = agent chưa dựng thẻ. */
  | { state: 'answered'; messageId: string; artifactFileId?: string };

export async function checkArtifactRun(run: { conversationId?: string; askedMessageId?: string }, devUser: string,
  signal?: AbortSignal): Promise<RunCheck> {
  if (!run.conversationId || !run.askedMessageId) return { state: 'running' };
  const page = await listMessages(run.conversationId, { devUser, signal });
  const items: Message[] = page.items;
  const asked = items.find((item) => item.message_id === run.askedMessageId);
  if (!asked) return { state: 'running' };
  // Chỉ tin của run gốc (không thuộc việc con) sau tin prompt.
  const after = items.filter((item) => item.sequence > asked.sequence && !item.thread_id);
  const result = after.find((item) => item.kind === 'result');
  if (result) {
    const card = (result.attachments ?? []).filter(isArtifactAttachment).at(-1);
    return { state: 'answered', messageId: result.message_id, artifactFileId: card?.file_id };
  }
  const waiting = after.some((item) => (item.kind === 'question' || item.kind === 'approval') && !item.decision);
  return { state: waiting ? 'needs_you' : 'running' };
}

/** Một lần dựng thẻ đang chạy (tạo mới, hoặc "Dựng lại" khi có `artifactId`). */
export interface PendingRun {
  id: string;
  /** Câu prompt người dùng gõ (gửi kèm khi ghim để thẻ ghi nguồn). */
  prompt: string;
  /** Câu thật sự gửi agent khi khác `prompt` ("Dựng lại": câu kèm file_id, §8.4); "Thử lại" gửi lại đúng câu này. */
  message?: string;
  agentId: string;
  /** Artifact đang dựng lại; không có = artifact mới. */
  artifactId?: string;
  conversationId?: string;
  askedMessageId?: string;
  /** Request của lần hỏi agent gần nhất (để huỷ). */
  requestId?: string;
  /**
   * starting: đang mở hội thoại · running: agent đang làm · needs_you: agent hỏi lại/xin duyệt · saving: đang ghim thẻ ·
   * no_card: agent trả lời mà không dựng thẻ · failed: lỗi (xem `error`).
   */
  status: 'starting' | 'running' | 'needs_you' | 'saving' | 'no_card' | 'failed';
  error?: string;
}

export function isRunActive(run: PendingRun): boolean {
  return run.status === 'starting' || run.status === 'running' || run.status === 'needs_you';
}

// Bộ nhớ của trang theo người dùng: rời workspace rồi quay lại vẫn thấy và theo dõi tiếp việc đang dựng.
const runsByUser = new Map<string, PendingRun[]>();
const listeners = new Set<() => void>();
const EMPTY: PendingRun[] = [];

function emit() {
  listeners.forEach((listener) => listener());
}

export const pendingRuns = {
  get: (devUser: string): PendingRun[] => runsByUser.get(devUser) ?? EMPTY,
  add(devUser: string, run: PendingRun) {
    runsByUser.set(devUser, [run, ...pendingRuns.get(devUser).filter((item) => item.id !== run.id)]);
    emit();
  },
  update(devUser: string, id: string, patch: Partial<PendingRun>) {
    runsByUser.set(devUser, pendingRuns.get(devUser).map((item) => (item.id === id ? { ...item, ...patch } : item)));
    emit();
  },
  remove(devUser: string, id: string) {
    runsByUser.set(devUser, pendingRuns.get(devUser).filter((item) => item.id !== id));
    emit();
  },
  /** Chỉ dùng trong test. */
  clear() {
    runsByUser.clear();
    emit();
  },
};

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function usePendingRuns(devUser: string): PendingRun[] {
  return useSyncExternalStore(subscribe, () => pendingRuns.get(devUser), () => EMPTY);
}
