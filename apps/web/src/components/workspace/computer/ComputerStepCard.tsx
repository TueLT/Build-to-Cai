import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Globe, Laptop } from 'lucide';
import {
  getComputerSession, type ComputerSessionView, type ComputerStepView,
} from '../../../api/client';
import { useApiResource } from '../../../api/useApiResource';
import { ApiErrorBanner } from '../../common/ApiStateBanner';
import { LoadingRegion } from '../../common/Loading';
import { MorphIcon } from '../../common/MorphIcon';
import { SegmentedSwitch } from '../../common/SegmentedSwitch';
import { RefName } from '../identityDisplay';
import { ComputerLiveView } from './ComputerLiveView';
import { ComputerScreenshot } from './ComputerScreenshot';
import { SignInForm } from './SignInForm';
import { describeAction, hostOf, reasonLabel } from './computerLabels';
import { useDeviceName } from './useDeviceName';

/** Lựa chọn của thẻ máy tính: bước cần người không có "yêu cầu làm lại" (người làm xong hoặc bỏ qua). */
export function computerChoices(step: ComputerStepView): ('approve' | 'reject' | 'revise')[] {
  return step.kind === 'action' ? ['approve', 'reject', 'revise'] : ['approve', 'reject'];
}

/** Khoá i18n của một lựa chọn trên thẻ máy tính (`computer.choice.<kind>.<choice>.label|hint|submit`). */
export function computerChoiceKey(step: ComputerStepView, choice: string, part: 'label' | 'hint' | 'submit'): string {
  return `computer.choice.${step.kind}.${choice}.${part}`;
}

/**
 * Thẻ máy tính trong phiếu duyệt bước (Spec 171 §3/§5, Spec 172 §3, PC-2, PC-3, PC-6):
 * - `action`: hành động hệ quả chờ duyệt — ảnh trang với khung phần tử sắp bấm, site, lý do cần duyệt.
 * - `sign_in`: agent nhờ đăng nhập — form đăng nhập riêng, hoặc tiếp quản trên live view.
 * - `handoff`: agent nhờ làm một bước (CAPTCHA, xác minh, thanh toán) — live view để tiếp quản; xong thì "Xong, tiếp tục",
 *   không làm thì "Bỏ qua".
 */
export function ComputerStepCard({ step, agentRef, devUser, pending, alwaysAllow = false, onAlwaysAllowChange }: {
  step: ComputerStepView;
  agentRef: string;
  devUser: string;
  /** Phiếu còn chờ: mới cần form/live view; phiếu đã quyết chỉ còn ảnh. */
  pending: boolean;
  /** Spec 173 §6: ô "Luôn cho phép site này trên máy này" của bước `device_site` (phiếu duyệt gửi khi Duyệt). */
  alwaysAllow?: boolean;
  onAlwaysAllowChange?: (value: boolean) => void;
}) {
  const { t } = useTranslation();
  const site = step.domain || hostOf(step.url);
  const page = step.title || hostOf(step.url);
  const human = step.kind !== 'action';
  const deviceName = useDeviceName(step.device_id, devUser);
  // Phiên vừa mở chưa có trang (about:blank): ảnh trắng không giúp người duyệt, chỉ hiện site sắp mở.
  const blankPage = !step.url || step.url.startsWith('about:');

  return (
    <section aria-label={t(`computer.step.${step.kind}.region`)} className="space-y-3" data-testid="computer-step"
      data-kind={step.kind}>
      <p className="text-sm font-semibold leading-snug text-[var(--foreground)]">
        <RefName refId={agentRef} className="font-semibold" />{' '}
        {step.kind === 'action'
          ? t('computer.step.action.lead', { what: lowerFirst(describeAction(t, step.member, {}, step.target_name) || step.description) })
          : step.kind === 'sign_in'
            ? t('computer.step.sign_in.lead', { site: site || t('computer.step.thisSite') })
            : t('computer.step.handoff.lead', { kind: t(`computer.handoffKind.${HANDOFF_KINDS.has(step.handoff_kind ?? '') ? step.handoff_kind : 'other'}`) })}
      </p>
      {human && step.reason_detail && (
        <blockquote className="border-s-2 border-[var(--border)] ps-3 text-sm text-[var(--foreground)]">{step.reason_detail}</blockquote>
      )}
      <dl className="grid grid-cols-[110px,1fr] gap-x-3 gap-y-1.5 text-xs">
        {site && (
          <>
            <dt className="text-[var(--muted-foreground)]">{t('computer.step.site')}</dt>
            <dd className="flex items-center gap-1.5 font-medium mono break-all" data-testid="computer-step-site">
              <MorphIcon icon={Globe} size={12} className="flex-none text-[var(--muted-foreground)]" />{site}
            </dd>
          </>
        )}
        {page && page !== site && !blankPage && (
          <>
            <dt className="text-[var(--muted-foreground)]">{t('computer.step.page')}</dt>
            <dd className="break-words" title={step.url}>{page}</dd>
          </>
        )}
        {step.device_id && (
          <>
            <dt className="text-[var(--muted-foreground)]">{t('computer.step.device')}</dt>
            <dd className="flex items-center gap-1.5 break-words" data-testid="computer-step-device">
              <MorphIcon icon={Laptop} size={12} className="flex-none text-[var(--muted-foreground)]" />
              {deviceName || t('computer.step.yourComputer')}
            </dd>
          </>
        )}
        {step.kind === 'action' && step.target_name && (
          <>
            <dt className="text-[var(--muted-foreground)]">{t('computer.step.target')}</dt>
            <dd className="break-words font-medium">“{step.target_name}”</dd>
          </>
        )}
        {step.kind === 'action' && (step.reason || step.reason_detail) && (
          <>
            <dt className="text-[var(--muted-foreground)]">{t('computer.step.why')}</dt>
            <dd className="break-words" data-testid="computer-step-reason">{reasonLabel(t, step.reason, step.reason_detail)}</dd>
          </>
        )}
      </dl>

      {human && pending ? (
        <HumanStep step={step} devUser={devUser} site={site} />
      ) : blankPage ? null : (
        <ComputerScreenshot actionId={step.action_id} devUser={devUser} viewport={step.viewport}
          highlight={step.highlight} alt={t('computer.step.screenshotAlt', { page: page || site })} />
      )}
      {step.reason === 'device_site' && step.device_id && site && pending && onAlwaysAllowChange && (
        <label className="flex items-start gap-2 text-xs">
          <input type="checkbox" className="mt-0.5 h-4 w-4 flex-none accent-[var(--selected)]" checked={alwaysAllow}
            onChange={(event) => onAlwaysAllowChange(event.target.checked)} data-testid="computer-step-always-allow" />
          <span>{t('computer.step.alwaysAllow', { site, device: deviceName || t('computer.step.thisComputer') })}</span>
        </label>
      )}
      {step.kind === 'action' && pending && (
        <p className="text-xs text-[var(--muted-foreground)]">
          {t(step.reason === 'device_site' ? 'computer.step.action.deviceNote' : 'computer.step.action.note')}
        </p>
      )}
    </section>
  );
}

const HANDOFF_KINDS = new Set(['captcha', 'verification', 'payment', 'other']);
/** Live view trong phiếu duyệt: khung hình, trạng thái và nút Tiếp quản / Trả quyền cùng nằm trong phần cuộn của phiếu. */
const DIALOG_SCREEN_MAX = 'calc(100dvh - 22rem)';

/** Câu hành động đứng giữa câu ("… muốn bấm “Gửi”"): chữ đầu viết thường. */
function lowerFirst(text: string | undefined): string {
  return text ? text.charAt(0).toLocaleLowerCase() + text.slice(1) : '';
}

/** Bước cần người: form đăng nhập riêng (`sign_in`) và live view để tiếp quản (cả hai loại). */
function HumanStep({ step, devUser, site }: { step: ComputerStepView; devUser: string; site: string }) {
  const { t } = useTranslation();
  const resource = useApiResource((signal) => getComputerSession(step.session_id, { devUser, signal }),
    [step.session_id, devUser]);
  const [session, setSession] = useState<ComputerSessionView | null>(null);
  useEffect(() => {
    if (resource.data) setSession(resource.data);
  }, [resource.data]);
  const [mode, setMode] = useState<'form' | 'live'>(step.kind === 'sign_in' ? 'form' : 'live');
  // Người chọn "Tiếp quản để đăng nhập": cuộn phiếu tới live view (khung hình nằm dưới phần mô tả của bước).
  const liveRef = useRef<HTMLDivElement>(null);
  const [chose, setChose] = useState(false);
  const loaded = session !== null;
  useEffect(() => {
    if (chose && mode === 'live' && loaded) liveRef.current?.scrollIntoView?.({ block: 'nearest' });
  }, [chose, mode, loaded]);

  return (
    <div className="space-y-3">
      {step.kind === 'sign_in' && (
        <SegmentedSwitch label={t('computer.step.sign_in.how')} value={mode} fill
          onChange={(value) => { setChose(true); setMode(value); }}
          options={[
            { value: 'form', label: t('computer.step.sign_in.form') },
            { value: 'live', label: t('computer.step.sign_in.live') },
          ]} />
      )}
      {step.kind === 'sign_in' && mode === 'form' && <SignInForm sessionId={step.session_id} devUser={devUser} site={site} />}
      {mode === 'live' && (
        session ? (
          <div ref={liveRef} className="space-y-2">
            <p className="text-xs text-[var(--muted-foreground)]">{t(`computer.step.${step.kind}.liveHint`)}</p>
            <ComputerLiveView session={session} devUser={devUser} onSessionChange={setSession} screenMaxHeight={DIALOG_SCREEN_MAX} />
          </div>
        ) : resource.error ? (
          resource.error.kind === 'not_found'
            ? <p className="text-xs text-[var(--muted-foreground)]">{t('computer.panel.notFound')}</p>
            : <ApiErrorBanner error={resource.error} onRetry={resource.reload} />
        ) : <LoadingRegion loading label={t('computer.panel.loading')} />
      )}
      <p className="text-xs text-[var(--muted-foreground)]">{t(`computer.step.${step.kind}.doneHint`)}</p>
    </div>
  );
}
