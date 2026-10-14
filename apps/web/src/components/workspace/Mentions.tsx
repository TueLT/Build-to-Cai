/**
 * @nhắc có màu (phản hồi Project Lead cho Spec 055, kiểu Grok Bot/Slack): mọi "@<tên>" — trong tin của người, tin của
 * agent, dòng việc "A01 → @A02", dòng hội thoại agent "A02 → @A01", câu agent hỏi người — là một nhãn màu: người theo màu
 * thành viên phòng (`memberTone(color_index)`, cùng màu với viền requester và huy hiệu), agent theo màu avatar mascot.
 *
 * Ai được nhắc lấy từ `messages.addressed_to` (`agent:<id>` / `user:<id>`); token trong chữ chỉ để biết đặt nhãn ở đâu
 * ("@<tên đầy đủ>", "@<id>", "@<tên ngắn>" như "@A02"). Màu là tín hiệu phụ: chữ "@<tên>" luôn có, tên đầy đủ ở tooltip.
 */
import React from 'react';
import { MASCOT_COLORS } from '../../lib/caiMascotSprite';
import type { MentionToken } from '../common/mentionTokens';
import type { MarkdownMentions } from '../common/Markdown';
import { splitMentions } from '../common/mentionTokens';
import { agentMascotColor } from './MultiAgentArchitectureDiagram';
import { useRefDescription, useRefDisplay } from './identityDisplay';
import { useOpenAgentProfile } from './agentProfileLink';

/** Sắc độ màu của một người (theo `color_index` thành viên phòng); không có provider → màu người đầu tiên (mòng két). */
const PersonHueContext = React.createContext<(ref: string) => number>(() => 176);

export function MentionColorProvider({ hueOf, children }: { hueOf: (ref: string) => number; children: React.ReactNode }) {
  return <PersonHueContext.Provider value={hueOf}>{children}</PersonHueContext.Provider>;
}

/** Sắc độ màu của người theo provider gần nhất (avatar, thanh màu câu trả lời dùng chung với @nhắc). */
export function usePersonHue(): (ref: string) => number {
  return React.useContext(PersonHueContext);
}

/** Ref của `addressed_to` (`agent:<id>`, `user:<id>`) → id. */
export function addresseeId(ref: string): string {
  return ref.replace(/^(agent|user):/, '');
}

/** Một lần nhắc: "@<tên>" theo màu người/agent. `text`: chữ đúng như trong tin (mặc định "@<tên hiển thị>").
 * `interactive = false`: nhắc nằm trong một nút khác (dòng việc bấm mở luồng) nên không thành nút mở hồ sơ. */
export function Mention({ refId, text, interactive = true }: { refId: string; text?: string; interactive?: boolean }) {
  const refDisplay = useRefDisplay();
  const hueOf = React.useContext(PersonHueContext);
  const id = addresseeId(refId);
  const display = refDisplay(id);
  const agent = refId.startsWith('agent:') || (!refId.startsWith('user:') && display.kind === 'agent');
  const mascot = agent ? MASCOT_COLORS[agentMascotColor(id)] : null;
  const style: Record<string, string> = mascot ? { '--mention': mascot.D, '--mention-dark': mascot.A }
    : { '--mention-hue': String(hueOf(id)) };
  const describe = useRefDescription();
  const openAgent = useOpenAgentProfile();
  // Màn hội thoại: @nhắc agent bấm được, mở hồ sơ agent ở khung bên phải.
  if (agent && openAgent && interactive) {
    return (
      <button type="button" data-testid="mention" data-mention={`agent:${id}`} title={describe(id) || display.label}
        onClick={() => openAgent(id)} className="mention mention-agent cursor-pointer hover:underline" style={style}>
        {text ?? `@${display.label}`}
      </button>
    );
  }
  return (
    <span data-testid="mention" data-mention={agent ? `agent:${id}` : `user:${id}`} title={describe(id) || display.label}
      className={`mention ${agent ? 'mention-agent' : 'mention-person'}`} style={style}>
      {text ?? `@${display.label}`}
    </span>
  );
}

/** Token "@…" chấp nhận cho các ref được nhắc: tên đầy đủ, id, tên ngắn (chữ đầu của tên agent "A02 …"; chữ cuối của
 * tên người "… Lan"). */
export function useMentionTokens(): (addressedTo: readonly string[] | null | undefined) => MentionToken[] {
  const refDisplay = useRefDisplay();
  return React.useCallback((addressedTo) => (addressedTo ?? []).flatMap((ref) => {
    const id = addresseeId(ref);
    const label = refDisplay(id).label.trim();
    const words = label.split(/\s+/).filter(Boolean);
    const short = ref.startsWith('user:') ? words[words.length - 1] : words[0];
    return [...new Set([label, id, short ?? ''])].filter((name) => name.length > 1)
      .map((name) => ({ token: `@${name}`, ref }));
  }), [refDisplay]);
}

/** Chữ thường có @nhắc màu (tin của người — bong bóng, dòng hội thoại agent). */
export function MentionText({ text, addressedTo }: { text: string; addressedTo?: readonly string[] | null }) {
  const tokensFor = useMentionTokens();
  const parts = splitMentions(text, tokensFor(addressedTo));
  return (
    <>
      {parts.map((part, index) => (typeof part === 'string'
        ? <React.Fragment key={index}>{part}</React.Fragment>
        : <Mention key={index} refId={part.ref} text={part.text} />))}
    </>
  );
}

/** @nhắc cho `Markdown` (tin của agent); không ai được nhắc → undefined (markdown như cũ). */
export function useMarkdownMentions(): (addressedTo: readonly string[] | null | undefined) => MarkdownMentions | undefined {
  const tokensFor = useMentionTokens();
  return React.useCallback((addressedTo) => {
    const tokens = tokensFor(addressedTo);
    return tokens.length ? { tokens, render: renderMention } : undefined;
  }, [tokensFor]);
}

function renderMention(ref: string, text: string): React.ReactNode {
  return <Mention refId={ref} text={text} />;
}
