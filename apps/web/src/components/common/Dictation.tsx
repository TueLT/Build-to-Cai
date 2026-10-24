import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Mic, Square } from 'lucide';
import { MorphIcon } from './MorphIcon';
import { toastWarning } from './Toaster';

/**
 * Đọc chính tả trong ô nhập (Spec 140 D14, CV-4): Web Speech API của trình duyệt, nút micro chỉ hiện khi trình duyệt hỗ
 * trợ. Giọng nói do trình duyệt xử lý, cAI không nhận hay lưu âm thanh. Chữ đang nghe hiện mờ ở dòng trên ô nhập; câu đã
 * chốt chèn vào vị trí con trỏ.
 */

interface RecognitionAlternative { transcript: string }
interface RecognitionResult { isFinal: boolean; 0: RecognitionAlternative }
interface RecognitionResultEvent { resultIndex: number; results: ArrayLike<RecognitionResult> }
interface RecognitionErrorEvent { error: string }
interface Recognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: RecognitionResultEvent) => void) | null;
  onerror: ((event: RecognitionErrorEvent) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}
type RecognitionConstructor = new () => Recognition;

function recognitionConstructor(): RecognitionConstructor | null {
  if (typeof window === 'undefined') return null;
  const speech = window as unknown as { SpeechRecognition?: RecognitionConstructor; webkitSpeechRecognition?: RecognitionConstructor };
  return speech.SpeechRecognition ?? speech.webkitSpeechRecognition ?? null;
}

export interface Dictation {
  supported: boolean;
  listening: boolean;
  /** Chữ đang nghe, chưa chốt. */
  interim: string;
  toggle: () => void;
  stop: () => void;
  /** Dừng và bỏ phần chưa chốt (lúc gửi tin: chữ nghe muộn không rơi vào ô vừa xóa). */
  cancel: () => void;
}

/** `onText` nhận từng câu đã chốt (đã bỏ khoảng trắng hai đầu). */
export function useDictation(onText: (text: string) => void): Dictation {
  const { t, i18n } = useTranslation();
  const [listening, setListening] = useState(false);
  const [interim, setInterim] = useState('');
  const recognition = useRef<Recognition | null>(null);
  const onTextRef = useRef(onText);
  onTextRef.current = onText;
  useEffect(() => () => recognition.current?.abort(), []);

  const stop = useCallback(() => recognition.current?.stop(), []);
  const cancel = useCallback(() => recognition.current?.abort(), []);
  const start = useCallback(() => {
    const Constructor = recognitionConstructor();
    if (!Constructor || recognition.current) return;
    const session = new Constructor();
    session.lang = i18n.language === 'en' ? 'en-US' : 'vi-VN';
    session.continuous = true;
    session.interimResults = true;
    session.onresult = (event) => {
      let pending = '';
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const result = event.results[index];
        const text = result[0].transcript.trim();
        if (result.isFinal) { if (text) onTextRef.current(text); } else pending += result[0].transcript;
      }
      setInterim(pending.trim());
    };
    session.onerror = (event) => {
      // Không nói gì hay tự dừng thì thôi; bị chặn micro hoặc dịch vụ nhận dạng lỗi thì nói cách xử lý.
      if (event.error === 'not-allowed' || event.error === 'service-not-allowed') toastWarning(t('dictation.denied'));
      else if (event.error !== 'no-speech' && event.error !== 'aborted') toastWarning(t('dictation.failed'));
    };
    session.onend = () => {
      recognition.current = null;
      setListening(false);
      setInterim('');
    };
    recognition.current = session;
    try {
      session.start();
      setListening(true);
    } catch {
      recognition.current = null;
      toastWarning(t('dictation.failed'));
    }
  }, [i18n.language, t]);
  const toggle = useCallback(() => (recognition.current ? stop() : start()), [start, stop]);
  return { supported: recognitionConstructor() !== null, listening, interim, toggle, stop, cancel };
}

/** Nút micro cạnh nút gửi; không hỗ trợ thì không có nút. */
export function DictationButton({ dictation, disabled = false }: { dictation: Dictation; disabled?: boolean }) {
  const { t } = useTranslation();
  if (!dictation.supported) return null;
  const label = dictation.listening ? t('dictation.stop') : t('dictation.start');
  return (
    <button
      type="button"
      // Không lấy focus khỏi ô nhập: câu đọc được chèn đúng chỗ con trỏ đang đứng.
      onMouseDown={(event) => event.preventDefault()}
      onClick={dictation.toggle}
      disabled={disabled && !dictation.listening}
      aria-pressed={dictation.listening}
      aria-label={label}
      title={`${label} · ${t('dictation.privacy')}`}
      className="composer-tool flex h-7 w-8 flex-none items-center justify-center rounded-md disabled:cursor-not-allowed disabled:opacity-30"
    >
      <MorphIcon icon={dictation.listening ? Square : Mic} size={dictation.listening ? 11 : 14}
        className={dictation.listening ? 'fill-current' : undefined} />
    </button>
  );
}

/** Dòng trên ô nhập khi đang nghe: chữ tạm hiện mờ. */
export function DictationPreview({ dictation }: { dictation: Dictation }) {
  const { t } = useTranslation();
  if (!dictation.listening) return null;
  return (
    <div role="status" aria-live="polite" data-testid="dictation-preview"
      className="flex min-w-0 items-center gap-2 px-3 pt-2 text-xs text-[var(--muted-foreground)]">
      <span aria-hidden="true" className="h-2 w-2 flex-none animate-pulse rounded-full bg-[var(--red)]" />
      <span className="min-w-0 truncate italic opacity-80">{dictation.interim || t('dictation.listening')}</span>
    </div>
  );
}

/** Chèn `text` vào `value` ở vùng chọn [start, end), thêm khoảng trắng nếu dính chữ; trả chữ mới và vị trí con trỏ. */
export function insertAt(value: string, start: number, end: number, text: string): { value: string; caret: number } {
  const before = value.slice(0, start);
  const after = value.slice(end);
  const lead = before && !/\s$/.test(before) ? ' ' : '';
  const trail = after && !/^\s/.test(after) ? ' ' : '';
  const inserted = `${lead}${text}${trail}`;
  return { value: `${before}${inserted}${after}`, caret: before.length + inserted.length };
}
