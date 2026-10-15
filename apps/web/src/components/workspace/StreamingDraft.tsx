import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { StreamingMarkdown } from '../common/Markdown';
import { canAnimate, subscribeFrames } from '../../lib/motion';
import { initialReveal, revealStep } from '../../lib/streamReveal';

/**
 * Số ký tự của `target` đang hiện: nhả dần theo khung hình (`revealStep`). Không animate được (giảm chuyển động, môi
 * trường không vẽ) thì hiện hết ngay. Vòng khung hình chỉ chạy khi còn chữ chờ, đuổi kịp thì tự dừng.
 */
export function useRevealedText(target: string, done: boolean): number {
  const animate = canAnimate();
  const [shown, setShown] = useState(0);
  const state = useRef(initialReveal());
  const latest = useRef({ target, done });
  latest.current = { target, done };
  const stop = useRef<(() => void) | null>(null);

  useEffect(() => {
    if (!animate || stop.current || state.current.shown >= target.length) return;
    let last: number | null = null;
    stop.current = subscribeFrames((now) => {
      const dt = last === null ? 16 : now - last;
      last = now;
      const next = revealStep(state.current, latest.current.target, dt, latest.current.done);
      state.current = next;
      setShown(next.shown);
      if (next.shown >= latest.current.target.length) { stop.current?.(); stop.current = null; }
    });
  }, [animate, target]);
  useEffect(() => () => { stop.current?.(); stop.current = null; }, []);

  return animate ? Math.min(shown, target.length) : target.length;
}

/**
 * Phần tạm của câu trả lời đang stream (Spec 021). Chữ hiện dần trong component này nên mỗi khung hình chỉ nó vẽ lại,
 * không phải cả luồng hội thoại. `onProgress` chạy sau mỗi lần chữ dài thêm (trước khi vẽ) để luồng bám đáy cùng khung hình.
 */
export function StreamingDraft({ text, done, className, onProgress }: {
  text: string; done: boolean; className?: string; onProgress?: () => void;
}) {
  const shown = useRevealedText(text, done);
  const progress = useRef(onProgress);
  progress.current = onProgress;
  useLayoutEffect(() => { progress.current?.(); }, [shown]);
  return <StreamingMarkdown className={className} text={text.slice(0, shown)} />;
}
