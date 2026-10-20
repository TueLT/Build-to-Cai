import { useEffect, useId, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ChevronDown } from 'lucide';
import { MorphIcon } from '../common/MorphIcon';
import {
  asApiError, describeApiError, type ApiError, type ChoiceAnswerCommand, type ChoiceAnswerView, type ChoiceOptionView,
  type ChoiceQuestionView,
} from '../../api/client';

/** Lựa chọn đang soạn của một câu; `other`: đang chọn "Khác" (chữ ở `otherText`). */
interface Draft {
  selected: number[];
  other: boolean;
  otherText: string;
}

const EMPTY_DRAFT: Draft = { selected: [], other: false, otherText: '' };
/** Spec 086 §3: chữ của "Khác" tối đa 500 ký tự (server kiểm lại). */
const OTHER_MAX_CHARS = 500;

/** Câu đã có câu trả lời hợp lệ: chọn một = đúng một phương án hoặc "Khác" có chữ; chọn nhiều = ít nhất một lựa chọn,
 * đã tick "Khác" thì phải có chữ. */
function answered(question: ChoiceQuestionView, draft: Draft): boolean {
  const otherFilled = draft.other && draft.otherText.trim() !== '';
  if (!question.multi_select) return draft.other ? otherFilled : draft.selected.length === 1;
  return (draft.selected.length > 0 || draft.other) && (!draft.other || otherFilled);
}

/** Câu trả lời gửi server: chỉ số phương án (0-based) và chữ của "Khác" — không gửi chữ "Khác". */
function answerOf(draft: Draft, questionIndex: number): ChoiceAnswerCommand {
  const other = draft.other ? draft.otherText.trim() : '';
  return {
    question_index: questionIndex, selected: [...draft.selected].sort((a, b) => a - b),
    ...(other ? { other_text: other } : {}),
  };
}

/** Câu trả lời đọc được ở bước xem lại: nhãn phương án, rồi chữ "Khác" (như tin trả lời server dựng). */
function summaryOf(question: ChoiceQuestionView, draft: Draft): string {
  const values = [...draft.selected].sort((a, b) => a - b).map((index) => question.options[index]?.label ?? '');
  if (draft.other && draft.otherText.trim()) values.push(draft.otherText.trim());
  return values.filter(Boolean).join(', ');
}

const CARD = 'mt-1 w-full max-w-[640px] rounded-xl border border-[var(--border)] bg-[var(--card)] p-3 '
  + 'text-[length:var(--chat-body)] leading-5 text-[var(--foreground)]';
const ROW = 'flex w-full min-w-0 items-start gap-2.5 rounded-lg border px-3 py-2 text-left transition-colors';
const rowTone = (on: boolean) => (on ? 'border-[var(--selected)] bg-[var(--selected-soft)]'
  : 'border-[var(--border)] bg-[var(--background)] hover:bg-[var(--secondary)]');
const ROW_DISABLED = 'disabled:cursor-not-allowed disabled:opacity-60 has-[:disabled]:cursor-not-allowed '
  + 'has-[:disabled]:opacity-60';

/** Dấu chọn của câu chọn một (trang trí; trạng thái đọc qua `aria-pressed` của hàng). */
function RadioMark({ on }: { on: boolean }) {
  return (
    <span aria-hidden="true" className={`mt-[3px] grid h-3.5 w-3.5 flex-none place-items-center rounded-full border ${
      on ? 'border-[var(--selected)]' : 'border-[var(--input)]'}`}>
      {on && <span className="h-1.5 w-1.5 rounded-full bg-[var(--selected)]" />}
    </span>
  );
}

/** Nhãn đậm, huy hiệu "Đề xuất", mô tả phụ của một phương án. */
function OptionText({ option }: { option: ChoiceOptionView }) {
  const { t } = useTranslation();
  return (
    <span className="min-w-0 flex-1">
      <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
        <span className="font-semibold">{option.label}</span>
        {option.recommended && <span className="badge info" data-testid="choice-recommended">{t('choice.recommended')}</span>}
      </span>
      {option.description && (
        <span className="mt-0.5 block text-[length:var(--chat-small)] text-[var(--muted-foreground)]">{option.description}</span>
      )}
    </span>
  );
}

/** Đầu câu: "n/N" (chỉ khi nhiều câu), chip `header`, gợi ý chọn nhiều. */
function QuestionHead({ question, index, total }: { question: ChoiceQuestionView; index: number; total: number }) {
  const { t } = useTranslation();
  return (
    <div className="flex flex-wrap items-center gap-2">
      {total > 1 && (
        <span data-testid="choice-counter" className="text-xs font-medium tabular-nums text-[var(--muted-foreground)]">
          {index + 1}/{total}
        </span>
      )}
      <span data-testid="choice-header" className="rounded-full bg-[var(--secondary)] px-2 py-0.5 text-xs font-medium">
        {question.header}
      </span>
      {question.multi_select && <span className="text-xs text-[var(--muted-foreground)]">{t('choice.multiHint')}</span>}
    </div>
  );
}

/** Chỉ xem (viewer không trả lời được, wait còn mở): mọi câu và phương án, không ô chọn. */
function ChoiceList({ choices }: { choices: ChoiceQuestionView[] }) {
  const { t } = useTranslation();
  return (
    <div role="group" aria-label={t('choice.region')} data-testid="choice-card" data-readonly="true" className={CARD}>
      <ol className="space-y-3">
        {choices.map((question, index) => (
          <li key={index} data-testid="choice-question">
            <QuestionHead question={question} index={index} total={choices.length} />
            <p className="mt-1.5 font-medium">{question.question}</p>
            <ul className="mt-1.5 space-y-1">
              {question.options.map((option, optionIndex) => (
                <li key={optionIndex} className="flex gap-2">
                  <span aria-hidden="true" className="text-[var(--muted-foreground)]">•</span>
                  <OptionText option={option} />
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ol>
    </div>
  );
}

/**
 * Tin trả lời trên thẻ trắc nghiệm (Spec 086): một thẻ hỏi–đáp trong chat thay cho chữ server dựng. Mỗi câu hai dòng:
 * câu hỏi, rồi lựa chọn của người trả lời (chữ ở "Khác" ghi kèm nhãn "Khác"). Bấm dòng đầu để thu gọn thành một dòng tóm
 * tắt các câu trả lời.
 */
export function ChoiceAnswerCard({ answers }: { answers: ChoiceAnswerView[] }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(true);
  const bodyId = useId();
  const valueOf = (item: ChoiceAnswerView) =>
    [...item.answers, ...(item.other_text ? [`${t('choice.other')}: ${item.other_text}`] : [])].join(', ');
  return (
    <div role="group" aria-label={t('choice.answered')} data-testid="choice-answer-card"
      className="mt-1 w-full max-w-[var(--prose-max)] rounded-xl border border-[var(--border)] bg-[var(--card)] px-3 py-2 text-[length:var(--chat-body)]">
      <button type="button" aria-expanded={open} aria-controls={bodyId} onClick={() => setOpen((value) => !value)}
        data-testid="choice-answer-toggle"
        className="flex w-full items-center gap-1.5 text-left text-xs font-medium text-[var(--muted-foreground)] hover:text-[var(--foreground)]">
        <span className="flex-none">{t('choice.answeredCount', { count: answers.length })}</span>
        {!open && <span className="min-w-0 flex-1 truncate text-[var(--foreground)]">{answers.map(valueOf).join(' · ')}</span>}
        <MorphIcon icon={ChevronDown} size={14} className={`ml-auto flex-none transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>
      {open && (
        <ul id={bodyId} className="mt-2 space-y-2.5">
          {answers.map((item, index) => (
            <li key={index} data-testid="choice-answer">
              <p className="break-words text-[var(--muted-foreground)]">{item.question}</p>
              <p className="flex gap-1.5 break-words font-medium">
                <span aria-hidden="true" className="flex-none text-[var(--muted-foreground)]">→</span>
                <span data-testid="choice-answer-value">{valueOf(item)}</span>
              </p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export interface ChoiceCardProps {
  /** 1–4 câu, mỗi câu 2–4 phương án (Spec 086); hàng "Khác: …" do thẻ thêm. */
  choices: ChoiceQuestionView[];
  /** Đang gửi tin/trả lời khác hoặc đang chờ run nhận câu trả lời: khóa thẻ. */
  busy?: boolean;
  /** Gửi MỘT reply cho cả thẻ; trả lỗi (409/422/403…) để hiện trên thẻ và giữ lựa chọn. Không truyền = chỉ xem. */
  onSubmit?: (answers: ChoiceAnswerCommand[]) => Promise<ApiError | null | void> | void;
  /** "Hoặc trả lời bằng chữ": khung soạn thành câu trả lời của lần chờ này (như nút "Trả lời"). */
  onReplyInText?: () => void;
}

/**
 * Thẻ trắc nghiệm dưới câu dẫn của tin câu hỏi (Spec 086 §5): mỗi lần một câu (đếm "n/N", chip `header`), phương án là
 * hàng bấm được, hàng cuối luôn là "Khác: …" có ô nhập chữ (model không tự viết phương án Khác). Câu chọn một: bấm phương
 * án là xong câu — một câu thì gửi ngay, nhiều câu thì sang câu kế; câu chọn nhiều hoặc trả lời "Khác" dùng nút Tiếp (một
 * câu: Gửi). Nhiều câu: bước xem lại (mỗi câu một dòng `header → câu trả lời`, bấm để sửa) rồi Gửi — cả thẻ là một reply
 * `choice_answers`. Lỗi hiện ngay trên thẻ, lựa chọn giữ nguyên để gửi lại.
 */
export function ChoiceCard({ choices, busy = false, onSubmit, onReplyInText }: ChoiceCardProps) {
  const { t } = useTranslation();
  const questionId = useId();
  const total = choices.length;
  const [drafts, setDrafts] = useState<Draft[]>(() => choices.map(() => EMPTY_DRAFT));
  // `step === total` là bước xem lại (chỉ khi nhiều câu).
  const [step, setStep] = useState(0);
  // Đang sửa một câu từ bước xem lại: xong câu thì về thẳng bước xem lại.
  const [editing, setEditing] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const otherInput = useRef<HTMLInputElement>(null);
  // Đổi câu (Tiếp, Quay lại, sửa từ bước xem lại): focus về ô chọn đầu của bước mới, không để focus rơi khỏi thẻ.
  const body = useRef<HTMLDivElement>(null);
  const moved = useRef(false);
  useEffect(() => {
    if (!moved.current) return;
    moved.current = false;
    body.current?.querySelector<HTMLElement>('button:not(:disabled), input:not(:disabled)')?.focus();
  }, [step]);

  if (!onSubmit || total === 0) return <ChoiceList choices={choices} />;
  const submit = onSubmit;

  const disabled = busy || submitting;
  const reviewing = total > 1 && step >= total;
  const index = Math.min(step, total - 1);
  const question = choices[index];
  const draft = drafts[index] ?? EMPTY_DRAFT;
  const valid = answered(question, draft);
  const complete = (list: Draft[]) => choices.every((item, i) => answered(item, list[i] ?? EMPTY_DRAFT));

  const change = (patch: Partial<Draft>): Draft[] => {
    const next = drafts.map((item, i) => (i === index ? { ...item, ...patch } : item));
    setDrafts(next);
    return next;
  };
  const send = async (list: Draft[]) => {
    if (disabled || !complete(list)) return;
    setSubmitting(true);
    setError(null);
    try {
      const failure = await submit(list.map((item, i) => answerOf(item, i)));
      if (failure) setError(failure);
    } catch (cause) {
      setError(asApiError(cause));
    } finally {
      setSubmitting(false);
    }
  };
  /** Xong câu đang mở: một câu → gửi; nhiều câu → câu kế (đang sửa từ bước xem lại → về bước xem lại). */
  const finish = (list: Draft[]) => {
    if (total === 1) { void send(list); return; }
    moved.current = true;
    setStep(editing ? total : index + 1);
    setEditing(false);
  };
  const pick = (option: number) => finish(change({ selected: [option], other: false }));
  const toggle = (option: number) => change({ selected: draft.selected.includes(option)
    ? draft.selected.filter((item) => item !== option) : [...draft.selected, option] });
  // Gõ chữ là chọn "Khác": câu chọn một thì thay phương án đang chọn; câu chọn nhiều thì tick theo việc có chữ hay không.
  const typeOther = (value: string) => change(question.multi_select
    ? { other: value.trim() !== '', otherText: value }
    : { other: true, selected: [], otherText: value });
  const back = () => { moved.current = true; setStep(reviewing ? total - 1 : index - 1); setEditing(false); };
  const edit = (questionIndex: number) => { moved.current = true; setStep(questionIndex); setEditing(true); };
  // Câu chọn một bấm phương án là xong; nút Tiếp/Gửi cho câu chọn nhiều, trả lời "Khác", hoặc quay lại câu đã trả lời.
  const showNext = question.multi_select || draft.other || (total > 1 && valid);
  // Câu chọn một: cả hàng "Khác" là nhãn của ô chữ (bấm đâu cũng vào ô); câu chọn nhiều: hàng có ô tick riêng.
  const OtherRow = question.multi_select ? 'div' : 'label';
  const errorText = (failure: ApiError) => (failure.code === 'invalid_choice_answer' ? t('choice.error.invalid')
    : failure.kind === 'conflict' ? t('choice.error.stale')
    : failure.kind === 'forbidden' ? t('choice.error.forbidden')
    : describeApiError(failure));
  const sendLabel = submitting ? t('choice.sending') : t('choice.send');

  return (
    <div role="group" aria-label={t('choice.region')} data-testid="choice-card" className={CARD}>
      <div ref={body}>
        {reviewing ? (
          <>
            <p className="font-semibold">{t('choice.review')}</p>
            <ul className="mt-2 space-y-1">
              {choices.map((item, i) => {
                const value = summaryOf(item, drafts[i] ?? EMPTY_DRAFT);
                return (
                  <li key={i}>
                    <button type="button" data-testid="choice-review-line" disabled={disabled}
                      aria-label={t('choice.edit', { header: item.header, answer: value || t('choice.noAnswer') })}
                      onClick={() => edit(i)}
                      className={`${ROW} items-center ${rowTone(false)} ${ROW_DISABLED}`}>
                      <span className="flex-none rounded-full bg-[var(--secondary)] px-2 py-0.5 text-xs font-medium">
                        {item.header}
                      </span>
                      <span aria-hidden="true" className="flex-none text-[var(--muted-foreground)]">→</span>
                      <span className={`min-w-0 flex-1 break-words ${value ? 'font-medium' : 'text-[var(--muted-foreground)]'}`}>
                        {value || t('choice.noAnswer')}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </>
        ) : (
          <fieldset disabled={disabled} aria-labelledby={questionId} className="min-w-0">
            <QuestionHead question={question} index={index} total={total} />
            <p id={questionId} className="mt-1.5 font-medium">{question.question}</p>
            <div className="mt-2 flex flex-col gap-1.5">
              {question.options.map((option, optionIndex) => {
                const checked = draft.selected.includes(optionIndex);
                // Câu chọn một: "Khác" đang chọn thì không phương án nào sáng.
                const on = !draft.other && checked;
                return question.multi_select ? (
                  <label key={optionIndex} className={`${ROW} cursor-pointer ${rowTone(checked)} ${ROW_DISABLED}`}>
                    <input type="checkbox" className="mt-[3px] h-3.5 w-3.5 flex-none accent-[var(--selected)]"
                      checked={checked} onChange={() => toggle(optionIndex)} />
                    <OptionText option={option} />
                  </label>
                ) : (
                  // Nút `aria-pressed`, không phải radio thật: radio đổi lựa chọn theo phím mũi tên, sẽ gửi/sang câu ngay
                  // khi người dùng bàn phím chỉ đang di chuyển giữa các phương án.
                  <button key={optionIndex} type="button" aria-pressed={on} onClick={() => pick(optionIndex)}
                    className={`${ROW} ${rowTone(on)} ${ROW_DISABLED}`}>
                    <RadioMark on={on} />
                    <OptionText option={option} />
                  </button>
                );
              })}
              {/* Hàng "Khác: …" luôn có (platform thêm); chữ gõ ở đây được gửi trong `other_text`. */}
              <OtherRow data-testid="choice-other" className={`${ROW} items-center ${rowTone(draft.other)} ${ROW_DISABLED}`}>
                {question.multi_select ? (
                  <label className="flex flex-none cursor-pointer items-center gap-2.5 font-semibold">
                    <input type="checkbox" className="h-3.5 w-3.5 flex-none accent-[var(--selected)]" checked={draft.other}
                      onChange={() => {
                        change({ other: !draft.other });
                        if (!draft.other) otherInput.current?.focus();
                      }} />
                    <span>{t('choice.other')}<span aria-hidden="true">:</span></span>
                  </label>
                ) : (
                  <span className="flex flex-none items-center gap-2.5 font-semibold" aria-hidden="true">
                    <RadioMark on={draft.other} />
                    <span>{t('choice.other')}:</span>
                  </span>
                )}
                <input ref={otherInput} type="text" maxLength={OTHER_MAX_CHARS}
                  className="control !h-8 min-w-0 flex-1 text-[length:var(--chat-body)]"
                  aria-label={t('choice.otherInput')} placeholder={t('choice.otherPlaceholder')} value={draft.otherText}
                  onChange={(event) => typeOther(event.target.value)}
                  onKeyDown={(event) => {
                    // Enter (không phải lúc bộ gõ đang ghép chữ) = Tiếp/Gửi khi câu đã hợp lệ.
                    if (event.key !== 'Enter' || event.nativeEvent.isComposing) return;
                    event.preventDefault();
                    if (valid) finish(drafts);
                  }} />
              </OtherRow>
            </div>
          </fieldset>
        )}
      </div>

      {(reviewing || index > 0 || showNext) && (
        <div className="mt-3 flex items-center gap-2">
          {(reviewing || index > 0) && (
            <button type="button" className="btn ghost !h-8 !px-3 text-xs" disabled={disabled} onClick={back}>
              {t('choice.back')}
            </button>
          )}
          <span className="flex-1" />
          {reviewing ? (
            <button type="button" className="btn primary !h-8 !px-3 text-xs" disabled={disabled || !complete(drafts)}
              onClick={() => void send(drafts)}>
              {sendLabel}
            </button>
          ) : showNext && (
            <button type="button" className="btn primary !h-8 !px-3 text-xs" disabled={disabled || !valid}
              onClick={() => finish(drafts)}>
              {total === 1 ? sendLabel : t('choice.next')}
            </button>
          )}
        </div>
      )}

      {error && (
        <p role="alert" data-testid="choice-error" className="mt-2 text-xs text-[var(--red)]">{errorText(error)}</p>
      )}
      {onReplyInText && (
        <button type="button" className="link mt-2 block text-xs text-[var(--muted-foreground)]" onClick={onReplyInText}>
          {t('choice.replyInText')}
        </button>
      )}
    </div>
  );
}
