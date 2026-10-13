import { composeWidget, createConversation, fetchFileContent, listMessages, postMessage, type Message } from '../../../api/client';
import { isWidgetAttachment, parseWidgetDocument } from './WidgetAttachment';
import type { UserWidget } from './widgetSpec';

/**
 * Dựng widget từ prompt bằng agent thật (bản thử):
 * 1. `startWidgetRun`: mở hội thoại riêng với agent dựng và gửi prompt như một request bình thường — agent lấy dữ liệu qua
 *    tool với quyền của người dùng, có audit, có duyệt như mọi request.
 * 2. `checkWidgetRun`: đọc lại tin của hội thoại; có kết quả cuối của run gốc sau tin prompt → soạn được; agent hỏi lại hoặc
 *    xin duyệt → cần người dùng mở hội thoại.
 * 3. `composeFromAnswer`: API soạn thẻ HTML từ đúng kết quả đó (một lượt model rẻ, không gọi tool); web render thẻ trong
 *    iframe sandbox (HtmlCard.tsx).
 */

/** Nhắc agent trả lời gọn, có số liệu, vì câu trả lời sẽ được soạn thành widget. */
function agentPrompt(prompt: string): string {
  return `${prompt}\n\n(Người dùng tạo widget cho workspace: dựng thẻ bằng widget_render nếu được; trả lời ngắn gọn các con `
    + 'số chính kèm đơn vị, so sánh nếu có, và việc cần làm tiếp nếu có.)';
}

export async function startWidgetRun(prompt: string, agentId: string, devUser: string) {
  const conversation = await createConversation(agentId, { devUser });
  return askAgain(conversation.conversation_id, prompt, agentId, devUser);
}

/** Gửi lại prompt trong hội thoại của widget ("Dựng lại"): agent chạy lại với dữ liệu mới nhất. */
export async function askAgain(conversationId: string, prompt: string, agentId: string, devUser: string) {
  const accepted = await postMessage(conversationId, { text: agentPrompt(prompt), target_agent_id: agentId }, { devUser });
  return { conversationId, askedMessageId: accepted.message_id };
}

export type RunCheck =
  | { state: 'running' }
  | { state: 'needs_you' }
  /** `widgetFileId`: agent đã tự dựng thẻ bằng tool `widget_render` (file `.widget.html` đính kèm kết quả). */
  | { state: 'answered'; messageId: string; widgetFileId?: string };

export async function checkWidgetRun(widget: UserWidget, devUser: string, signal?: AbortSignal): Promise<RunCheck> {
  if (!widget.conversationId || !widget.askedMessageId) return { state: 'running' };
  const page = await listMessages(widget.conversationId, { devUser, signal });
  const items: Message[] = page.items;
  const asked = items.find((item) => item.message_id === widget.askedMessageId);
  if (!asked) return { state: 'running' };
  // Chỉ tin của run gốc (không thuộc việc con) sau tin prompt.
  const after = items.filter((item) => item.sequence > asked.sequence && !item.thread_id);
  const result = after.find((item) => item.kind === 'result');
  if (result) {
    const card = (result.attachments ?? []).find(isWidgetAttachment);
    return { state: 'answered', messageId: result.message_id, widgetFileId: card?.file_id };
  }
  const waiting = after.some((item) => (item.kind === 'question' || item.kind === 'approval') && !item.decision);
  return { state: waiting ? 'needs_you' : 'running' };
}

/** Thẻ agent đã dựng bằng `widget_render`: dùng thẳng, không cần lượt soạn. */
export async function readAgentCard(fileId: string, devUser: string) {
  const text = await (await fetchFileContent(fileId, { devUser })).text();
  return parseWidgetDocument(text);
}

export async function composeFromAnswer(widget: UserWidget, messageId: string, devUser: string) {
  return composeWidget(
    { conversation_id: widget.conversationId!, message_id: messageId, prompt: widget.prompt }, { devUser });
}
