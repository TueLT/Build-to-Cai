import React, { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ArrowDown } from 'lucide';
import type { Message } from '../../api/client';
import { MorphIcon } from '../common/MorphIcon';
import { isAgentDialogue } from './conversationTimeline';

/** Cách đáy vùng tin nhắn dưới ngưỡng này (px) thì coi như đang ở đáy: tin mới tới sẽ tự cuộn theo. */
export const STICK_TO_BOTTOM_PX = 80;

/**
 * Phần "theo vị trí cuộn" của luồng tin: mép mờ trên/dưới (còn nội dung khuất phía đó) và nút về đáy / "↓ N tin mới"
 * (kiểu Slack). Trạng thái cuộn là của riêng phần này, nên cuộn không render lại màn hội thoại; nó vẫn cập nhật
 * `stickToBottom`/`lastScrollTop` (ref của màn hội thoại) để tin mới tự kéo theo khi người dùng đang ở đáy.
 */
export function ConversationScrollChrome({ scrollRef, stickToBottom, lastScrollTop, latestSequence, history, viewerId,
  isEmpty, onJumpToBottom }: {
  scrollRef: React.RefObject<HTMLDivElement | null>;
  stickToBottom: React.MutableRefObject<boolean>;
  lastScrollTop: React.MutableRefObject<number>;
  /** Sequence của tin mới nhất: mốc "đã thấy" lúc người dùng rời đáy. */
  latestSequence: number;
  /** Tin của luồng chính (không gồm lượt nhắn tiếp trong luồng của việc). */
  history: Message[];
  viewerId: string;
  isEmpty: boolean;
  onJumpToBottom: () => void;
}) {
  const { t } = useTranslation();
  const [atBottom, setAtBottom] = useState(true);
  // Mép luồng tin mờ dần (như Claude desktop) ở phía còn nội dung bị cuộn khuất: trên khi đã cuộn khỏi đầu, dưới khi chưa
  // tới đáy; ở đỉnh/đáy thì không mờ để tin đầu và tin cuối rõ.
  const [scrolled, setScrolled] = useState(false);
  // Tin mới nhất lúc người dùng rời đáy (null = đang ở đáy).
  const [awaySequence, setAwaySequence] = useState<number | null>(null);
  const latestRef = useRef(latestSequence);
  latestRef.current = latestSequence;

  useEffect(() => {
    const element = scrollRef.current;
    if (!element) return;
    // Chỉ cuộn lên mới bỏ bám đáy: cuộn xuống do chương trình (smooth) đi qua vị trí giữa không làm mất bám đáy.
    const onScroll = () => {
      const nearBottom = element.scrollHeight - element.scrollTop - element.clientHeight < STICK_TO_BOTTOM_PX;
      if (nearBottom) stickToBottom.current = true;
      else if (element.scrollTop < lastScrollTop.current) stickToBottom.current = false;
      lastScrollTop.current = element.scrollTop;
      setAtBottom(nearBottom);
      setScrolled(element.scrollTop > 0);
      setAwaySequence((value) => (nearBottom ? null : value ?? latestRef.current));
    };
    element.addEventListener('scroll', onScroll);
    return () => element.removeEventListener('scroll', onScroll);
  }, [scrollRef, stickToBottom, lastScrollTop]);

  /* Nút "↓ N tin mới": tin của người khác/agent tới sau lúc rời đáy — không tính câu tiến độ và trao đổi giữa agent chỉ
     nằm trong luồng của việc. */
  const newBelow = React.useMemo(() => (awaySequence === null ? 0 : history.filter((message) => message.sequence > awaySequence
    && message.author_ref !== viewerId && message.kind !== 'progress'
    && (!isAgentDialogue(message) || message.kind === 'delegation')).length), [awaySequence, history, viewerId]);

  if (isEmpty) return null;
  return (
    <>
      <div aria-hidden="true" className={`chat-edge top ${scrolled ? 'show' : ''}`} />
      <div aria-hidden="true" className={`chat-edge bottom ${atBottom ? '' : 'show'}`} />
      {!atBottom && (newBelow > 0 ? (
        <button
          type="button"
          data-testid="new-messages"
          onClick={onJumpToBottom}
          className="absolute bottom-3 left-1/2 z-10 flex h-8 -translate-x-1/2 items-center gap-1.5 rounded-full bg-[var(--foreground)] px-3.5 text-[length:var(--chat-small)] font-semibold text-[var(--background)] shadow-md transition hover:opacity-90"
        >
          <MorphIcon icon={ArrowDown} size={14} />
          {t('conversation.newBelow', { count: newBelow })}
        </button>
      ) : (
        <button
          type="button"
          onClick={onJumpToBottom}
          aria-label={t('conversation.scrollToBottom')}
          title={t('conversation.scrollToBottom')}
          className="absolute bottom-3 left-1/2 z-10 flex h-8 w-8 -translate-x-1/2 items-center justify-center rounded-full border border-[var(--border)] bg-[var(--card)] text-[var(--muted-foreground)] shadow-md transition hover:text-[var(--foreground)]"
        >
          <MorphIcon icon={ArrowDown} size={16} />
        </button>
      ))}
    </>
  );
}
