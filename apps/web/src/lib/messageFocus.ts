/**
 * Mở một tin nhắn từ kết quả tìm (Spec 140 D4): hội thoại tải xong thì cuộn tới tin (`#message-<id>`, có ở mọi loại tin)
 * và nháy viền một lần. Tin chưa hiện (lịch sử còn đang tải) thì chờ tối đa `WAIT_MS`; không thấy thì thôi, hội thoại
 * vẫn mở.
 */
const WAIT_MS = 6000;
const FLASH_MS = 2000;

export function focusMessageWhenReady(messageId: string): () => void {
  const id = `message-${messageId}`;
  let observer: MutationObserver | null = null;
  let timer = 0;
  const stop = () => { observer?.disconnect(); observer = null; window.clearTimeout(timer); };
  const reveal = () => {
    const element = document.getElementById(id);
    if (!element) return false;
    stop();
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    element.scrollIntoView?.({ block: 'center', behavior: reduce ? 'auto' : 'smooth' });
    element.classList.add('message-focus');
    window.setTimeout(() => element.classList.remove('message-focus'), FLASH_MS);
    return true;
  };
  if (!reveal()) {
    observer = new MutationObserver(() => { reveal(); });
    observer.observe(document.body, { childList: true, subtree: true });
    timer = window.setTimeout(stop, WAIT_MS);
  }
  return stop;
}
