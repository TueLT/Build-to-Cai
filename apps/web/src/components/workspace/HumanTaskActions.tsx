import React, { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  ApiError, cancelTask, submitTaskResult, type HumanTaskResultView, type TaskView,
} from '../../api/client';
import { ApiErrorBanner } from '../common/ApiStateBanner';

const TERMINAL: TaskView['status'][] = ['completed', 'failed', 'cancelled'];

const asError = (cause: unknown) => cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });

/** Kết quả đã ghi của human task (người nhận gửi, requester hủy, không được duyệt, run cha dừng). */
export function HumanResult({ result }: { result: HumanTaskResultView }) {
  const { t } = useTranslation();
  return (
    <section aria-label={t('tasks.human.received')} className="rounded-xl border border-[var(--border)] bg-[var(--card)] p-3 space-y-1.5 text-xs">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="font-semibold">{t('tasks.human.received')}</span>
        <span className={`badge ${result.outcome === 'done' ? 'green' : 'red'}`}>
          {t(result.outcome === 'done' ? 'tasks.human.done' : 'tasks.human.cannotDo')}
        </span>
        <span className="badge">{t(`tasks.human.reason.${result.reason}`)}</span>
      </div>
      {result.summary && <p className="whitespace-pre-wrap break-words">{result.summary}</p>}
      {(result.refs ?? []).length > 0 && (
        <ul className="list-disc pl-4 text-[var(--muted-foreground)]">
          {(result.refs ?? []).map((ref) => <li key={ref} className="break-all">{ref}</li>)}
        </ul>
      )}
    </section>
  );
}

/**
 * Thao tác trên human task (Spec 009 §3, S4): người nhận "Gửi kết quả" (một lần), người yêu cầu
 * "Hủy". Nút hiện theo vai trò trên dữ liệu task; quyền thật do API kiểm, lỗi 403/409 hiển thị nguyên.
 *
 * Trả về fragment (không bọc div): thanh "Hủy việc" là `sticky` dính đáy và phải là con trực tiếp của
 * vùng nội dung Inspector thì mới dính đáy suốt khi cuộn. `showResult=false` khi nơi gọi tự hiện kết quả
 * đã ghi ở chỗ khác (Inspector đặt kết quả lên đầu).
 */
export function HumanTaskActions({ task, devUser, onChanged, showResult = true }: {
  task: TaskView; devUser: string; onChanged: () => void; showResult?: boolean;
}) {
  const { t } = useTranslation();
  const [outcome, setOutcome] = useState<'done' | 'cannot_do'>('done');
  const [summary, setSummary] = useState('');
  const [refs, setRefs] = useState('');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  // Hủy việc là thao tác không hoàn tác: ẩn sau link "Hủy việc…", bấm mới mở ô lý do + nút xác nhận.
  const [confirmingCancel, setConfirmingCancel] = useState(false);
  const live = useRef(true);
  useEffect(() => { live.current = true; return () => { live.current = false; }; }, []);

  if (task.assignee_kind !== 'user') return null;
  const open = !TERMINAL.includes(task.status) && !task.human_result;
  const isAssignee = task.assignee_ref === devUser;
  const isRequester = task.requester_ref === devUser;

  async function run(action: () => Promise<unknown>, done: string) {
    setBusy(true); setError(null); setNotice(null);
    try {
      await action();
      if (!live.current) return;
      setNotice(done);
      onChanged();
    } catch (cause) {
      if (live.current) setError(asError(cause));
    } finally {
      if (live.current) setBusy(false);
    }
  }

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    if (!summary.trim()) { setFormError(t('tasks.human.summaryRequired')); return; }
    setFormError(null);
    const refList = refs.split('\n').map((line) => line.trim()).filter(Boolean);
    void run(() => submitTaskResult(task.task_id, { outcome, summary: summary.trim(), refs: refList }, { devUser }),
      t('tasks.human.submitted'));
  };

  const cancel = (event: React.FormEvent) => {
    event.preventDefault();
    void run(() => cancelTask(task.task_id, { reason: reason.trim() || null }, { devUser }), t('tasks.human.cancelled'));
  };

  const inputClass = 'w-full rounded-lg border border-[var(--input)] bg-[var(--background)] p-2 text-xs outline-none focus:border-[var(--ring)]';

  return (
    <>
      {showResult && task.human_result && <HumanResult result={task.human_result} />}
      {notice && <p role="status" className="text-xs text-[var(--green)]">{notice}</p>}
      {error && <ApiErrorBanner error={error} />}

      {open && isAssignee && !notice && (
        <form onSubmit={submit} className="space-y-2.5 rounded-xl border border-[var(--border)] p-3 text-xs" aria-label={t('tasks.human.resultTitle')}>
          <h3 className="font-semibold">{t('tasks.human.resultTitle')}</h3>
          <fieldset disabled={busy} className="space-y-2.5">
            <div role="radiogroup" aria-label={t('tasks.human.outcome')} className="flex gap-3">
              {(['done', 'cannot_do'] as const).map((value) => (
                <label key={value} className="flex items-center gap-1.5">
                  <input type="radio" name={`outcome-${task.task_id}`} value={value} checked={outcome === value}
                    onChange={() => setOutcome(value)} />
                  {t(value === 'done' ? 'tasks.human.done' : 'tasks.human.cannotDo')}
                </label>
              ))}
            </div>
            <label className="block space-y-1">
              <span>{t('tasks.human.summary')}</span>
              <textarea className={inputClass} rows={3} value={summary} onChange={(event) => setSummary(event.target.value)} />
            </label>
            {formError && <p role="alert" className="text-[var(--red)]">{formError}</p>}
            <label className="block space-y-1">
              <span>{t('tasks.human.refs')}</span>
              <textarea className={inputClass} rows={2} value={refs} onChange={(event) => setRefs(event.target.value)} />
            </label>
            <button type="submit" className="btn primary text-xs">
              {busy ? t('tasks.human.submitting') : t('tasks.human.submit')}
            </button>
          </fieldset>
        </form>
      )}

      {open && isRequester && !notice && (
        // -bottom-5: sticky tính theo mép trong padding (20px) của .inspector; bottom-0 để hở khe 20px, chữ lọt xuống dưới thanh khi cuộn.
        <div className="sticky -bottom-5 z-10 -mx-5 -mb-5 mt-auto border-t border-[var(--border)] bg-[var(--background)] px-5 py-3 text-xs">
          {confirmingCancel ? (
            <form onSubmit={cancel} className="space-y-2.5" aria-label={t('tasks.human.cancelTitle')}>
              <h3 className="font-semibold text-[var(--red)]">{t('tasks.human.cancelTitle')}</h3>
              <fieldset disabled={busy} className="space-y-2.5">
                <label className="block space-y-1">
                  <span>{t('tasks.human.cancelReason')}</span>
                  <input className={inputClass} value={reason} autoFocus onChange={(event) => setReason(event.target.value)} />
                </label>
                <div className="flex items-center justify-end gap-2">
                  <button type="button" className="btn ghost text-xs" onClick={() => { setConfirmingCancel(false); setError(null); }}>
                    {t('tasks.human.keep')}
                  </button>
                  <button type="submit" className="btn ghost text-xs text-[var(--red)]">
                    {busy ? t('tasks.human.cancelling') : t('tasks.human.cancel')}
                  </button>
                </div>
              </fieldset>
            </form>
          ) : (
            <div className="flex justify-end">
              <button type="button" className="text-xs font-medium text-[var(--red)] hover:underline" onClick={() => setConfirmingCancel(true)}>
                {t('tasks.human.cancelStart')}
              </button>
            </div>
          )}
        </div>
      )}
    </>
  );
}
