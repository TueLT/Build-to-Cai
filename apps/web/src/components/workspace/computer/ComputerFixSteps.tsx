import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  asApiError, endComputerSession, resetComputer, type ComputerSessionView,
} from '../../../api/client';
import { Disclosure } from '../../common/Disclosure';
import { Modal } from '../../common/Modal';
import { toastApiError, toastSuccess } from '../../common/Toaster';
import { useRefDisplay } from '../identityDisplay';

type Step = 'retry' | 'reopen' | 'update' | 'recover' | 'reset';

/**
 * Sửa máy tính bị kẹt theo thứ tự cố định (ER-4, như Grok Bot): **Thử lại** (nối lại live view) → **Mở lại** (đọc lại
 * phiên, vé mới) → **Cập nhật** (tải bản mới nhất của cAI) → **Khôi phục** (kết thúc phiên; bước kế của agent mở máy
 * mới, giữ đăng nhập) → **Đặt lại** (xoá hồ sơ của máy, tuỳ chọn cả mật khẩu đã lưu). Bước sau mạnh tay hơn bước trước.
 */
export function ComputerFixSteps({ session, devUser, onRetry, onReopen, onSessionChange, collapsed = false,
  compact = false }: {
  session: ComputerSessionView;
  devUser: string;
  /** Có khi live view đang không kết nối được. */
  onRetry?: () => void;
  onReopen: () => void;
  onSessionChange: (session: ComputerSessionView) => void;
  /** Gói trong "Máy tính không phản hồi?" (luôn có trong panel); không gói khi hiện trên khung hình mất kết nối. */
  collapsed?: boolean;
  /** Một hàng nút đánh số, lời giải thích là mô tả của nút: vừa khung hình mất kết nối (kể cả trên điện thoại). */
  compact?: boolean;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const [running, setRunning] = useState<Step | null>(null);
  const [confirmReset, setConfirmReset] = useState(false);
  const [withLogins, setWithLogins] = useState(false);
  const agent = refDisplay(session.agent_id).label;

  const recover = async () => {
    setRunning('recover');
    try {
      const receipt = await endComputerSession(session.session_id, { devUser });
      if (receipt.session) onSessionChange(receipt.session);
      toastSuccess(t('computer.fix.recover.done', { agent }));
    } catch (cause) {
      toastApiError(asApiError(cause));
    } finally {
      setRunning(null);
    }
  };
  const reset = async () => {
    setRunning('reset');
    try {
      const receipt = await resetComputer(session.agent_id, { logins: withLogins }, { devUser });
      setConfirmReset(false);
      onReopen();
      toastSuccess(t('computer.fix.reset.done', { agent, count: receipt.logins }));
    } catch (cause) {
      toastApiError(asApiError(cause));
    } finally {
      setRunning(null);
    }
  };

  const steps: { id: Step; run: () => void }[] = [
    ...(onRetry ? [{ id: 'retry' as const, run: onRetry }] : []),
    { id: 'reopen', run: onReopen },
    { id: 'update', run: () => window.location.reload() },
    { id: 'recover', run: () => void recover() },
    { id: 'reset', run: () => setConfirmReset(true) },
  ];
  const list = compact ? (
    <ol className="flex flex-wrap justify-center gap-1.5 text-xs" data-testid="computer-fix-steps">
      {steps.map((step, index) => (
        <li key={step.id} className="flex items-center gap-1">
          <span aria-hidden="true" className="text-[var(--muted-foreground)]">{index + 1}.</span>
          <button type="button" className={`btn !h-7 text-xs ${index === 0 ? 'primary' : 'ghost'}`}
            disabled={running !== null} onClick={step.run} title={t(`computer.fix.${step.id}.hint`, { agent })}
            aria-describedby={`computer-fix-${session.session_id}-${step.id}`} data-testid={`computer-fix-${step.id}`}>
            {t(`computer.fix.${step.id}.label`)}
          </button>
          <span id={`computer-fix-${session.session_id}-${step.id}`} className="sr-only">
            {t(`computer.fix.${step.id}.hint`, { agent })}
          </span>
        </li>
      ))}
    </ol>
  ) : (
    <ol className="space-y-1.5 text-left text-xs" data-testid="computer-fix-steps">
      {steps.map((step, index) => (
        <li key={step.id} className="flex items-start gap-2">
          <span aria-hidden="true" className="mt-1 w-4 flex-none text-right text-[var(--muted-foreground)]">{index + 1}.</span>
          <div className="min-w-0 flex-1">
            <button type="button" className="btn ghost !h-7 text-xs" disabled={running !== null} onClick={step.run}
              data-testid={`computer-fix-${step.id}`}>
              {t(`computer.fix.${step.id}.label`)}
            </button>
            <p className="mt-0.5 text-[var(--muted-foreground)]">{t(`computer.fix.${step.id}.hint`, { agent })}</p>
          </div>
        </li>
      ))}
    </ol>
  );

  return (
    <>
      {collapsed ? <Disclosure label={t('computer.fix.title')}>{list}</Disclosure> : list}
      <Modal isOpen={confirmReset} onClose={() => setConfirmReset(false)} size="sm"
        title={t('computer.fix.reset.confirmTitle', { agent })}
        footer={(
          <>
            <button type="button" className="btn ghost text-xs" onClick={() => setConfirmReset(false)}>{t('computer.cancel')}</button>
            <button type="button" className="btn danger text-xs" disabled={running !== null} onClick={() => void reset()}
              data-testid="computer-reset-confirm">
              {t('computer.fix.reset.label')}
            </button>
          </>
        )}>
        <div className="space-y-3 text-sm">
          <p>{t('computer.fix.reset.confirmBody', { agent })}</p>
          <label className="flex items-start gap-2">
            <input type="checkbox" className="mt-1 h-4 w-4 accent-[var(--selected)]" checked={withLogins}
              onChange={(event) => setWithLogins(event.target.checked)} />
            <span>{t('computer.fix.reset.withLogins')}</span>
          </label>
        </div>
      </Modal>
    </>
  );
}
