import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { formatDateTime, formatMoney } from '../../lib/locale';
import {
  addComputerDeviceSite,
  asApiError,
  ApiError,
  DecisionChoice,
  DecisionReceipt,
  EffectPayload,
  EffectView,
  StepApprovalView,
  type ApprovalView,
  POLL_INTERVAL_MS,
  POLL_MAX_ATTEMPTS,
  getApproval,
  getEffect,
  postDecision,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { toastApiError } from '../common/Toaster';
import { LoadingRegion } from '../common/Loading';
import { MorphIcon } from '../common/MorphIcon';
import { X, ShieldCheck } from 'lucide';
import { Disclosure } from '../common/Disclosure';
import { Markdown } from '../common/Markdown';
import { useDialogFocus } from '../common/useDialogFocus';
import { RefAvatar, RefName, useHumanizeRefs, useRefDisplay } from './identityDisplay';
import { stripCitations } from './displayText';
import { useDirectory } from '../../api/useDirectory';
import { MessageSources } from './MessageSources';
import { CalendarErrorNotice, MeetingEffectCard, calendarAction, calendarErrorCode } from './MeetingEffectCard';
import { TemplateUpdateCard } from './TemplateUpdateCard';
import { ComputerStepCard, computerChoiceKey, computerChoices } from './computer/ComputerStepCard';
import { AlwaysAllowOption, AutoReviewNote, DraftEditor, EditedSummary, changedEdits } from './ApprovalRuleControls';
import {
  effectStatusLabel,
  HANDOFF_STATUS_TONE,
  proposalStatusLabel,
} from './apiLabels';

type ToolEffect = NonNullable<ApprovalView['tool_effect']>;

interface ApprovalPanelProps {
  proposalId: string;
  /** Giá trị X-Dev-User đang chọn; đổi persona phải đọc lại phiếu bằng quyền mới. */
  devUser: string;
  onClose: () => void;
  onAccepted?: (runId: string, revision: number) => void;
}

/** Lựa chọn quyết định; nhãn/gợi ý ở `approval.choice.<value>` (ngôn ngữ nghiệp vụ, không dùng thuật ngữ kỹ thuật). */
const CHOICES: DecisionChoice[] = ['approve', 'reject', 'revise'];

type ApprovalKind = NonNullable<ApprovalView['kind']>;

/** Màu badge trạng thái phiếu (class `.badge` trong styles.css). */
const STATUS_BADGE_TONE: Record<ApprovalView['status'], string> = {
  approved: 'green',
  rejected: 'red',
  superseded: '',
  pending: 'decide',
};

/** Hành động cụ thể của bước (tool/giao việc) ở dạng đọc được; không dựng nội dung ngoài payload. */
function StepAction({ action }: { action: Record<string, unknown> }) {
  const { t } = useTranslation();
  const kind = action.outcome_kind;
  if (kind === 'delegate' && Array.isArray(action.assignments)) {
    return (
      <div>
        <p className="font-medium">{t('approval.step.delegate')}</p>
        <ul className="mt-1 space-y-1.5">
          {(action.assignments as Record<string, unknown>[]).map((item, index) => (
            <li key={index} className="flex flex-wrap items-center gap-1.5">
              <RefName refId={String(item.target_agent_id ?? '')} className="font-medium" />
              <span className="text-[var(--muted-foreground)]">— {String(item.objective ?? '')}</span>
            </li>
          ))}
        </ul>
      </div>
    );
  }
  if (kind === 'tool_request') {
    const { outcome_kind: _kind, tool, ...rest } = action;
    return (
      <div>
        <p className="font-medium">{t('approval.step.tool')}: <span className="mono break-all">{String(tool ?? '')}</span></p>
        <pre className="mt-1 whitespace-pre-wrap break-words rounded-md bg-[var(--secondary)] p-2 text-xs">
          {JSON.stringify(rest, null, 2)}
        </pre>
      </div>
    );
  }
  return (
    <pre className="whitespace-pre-wrap break-words rounded-md bg-[var(--secondary)] p-2 text-xs">
      {JSON.stringify(action, null, 2)}
    </pre>
  );
}

type PlanApproval = NonNullable<ApprovalView['plan']>;

/** Kế hoạch xin duyệt (kind = plan, Spec 042): các bước + agent nhận, câu hỏi mở (sửa đổi 12/10/2026: không hiện phạm vi,
    giả định). Sửa kế hoạch làm ở thẻ kế
    hoạch trong hội thoại; ở đây duyệt / yêu cầu lập lại (kèm góp ý) / từ chối như mọi phiếu. */
function PlanDetails({ plan }: { plan: PlanApproval }) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  return (
    <div className="space-y-2" aria-label={t('approval.kind.plan')}>
      <ol className="list-decimal space-y-1 pl-5">
        {plan.steps.map((step) => (
          <li key={step.step_id}>
            <span className="font-medium text-[var(--foreground)]">{stripCitations(step.title)}</span>
            {' — '}
            {step.agent_ref ? refDisplay(step.agent_ref).label : t('plan.selfStep', { name: refDisplay(plan.agent_ref).label })}
            {step.expected_output && <span className="block text-[var(--muted-foreground)]">{t('plan.expected', { text: stripCitations(step.expected_output) })}</span>}
          </li>
        ))}
      </ol>
      {(plan.open_questions ?? []).length > 0 && (
        <p><span className="font-semibold">{t('plan.openQuestions')}: </span>{(plan.open_questions ?? []).map((item) => stripCitations(item)).join('; ')}</p>
      )}
      {plan.revision_of ? (
        <p className="text-[var(--amber)]">{t('plan.revisionOf', { revision: plan.revision_of })}</p>
      ) : null}
    </div>
  );
}

/** Bước agent xin duyệt (kind = step): mô tả, lý do, nguồn yêu cầu, hành động, corpus cần duyệt. */
function StepDetails({ step }: { step: StepApprovalView }) {
  const { t } = useTranslation();
  return (
    <dl className="grid grid-cols-[minmax(0,130px),minmax(0,1fr)] gap-x-3 gap-y-2.5" aria-label={t('approval.kind.step')}>
      <dt className="text-[var(--muted-foreground)]">{t('approval.step.description')}</dt>
      <dd className="whitespace-pre-wrap break-words font-medium text-[var(--foreground)]">{step.description}</dd>
      <dt className="text-[var(--muted-foreground)]">{t('approval.step.reason')}</dt>
      <dd className="whitespace-pre-wrap break-words">{step.reason}</dd>
      <dt className="text-[var(--muted-foreground)]">{t('approval.step.origin')}</dt>
      <dd>{t(`approval.step.${step.origin}`)}</dd>
      <dt className="text-[var(--muted-foreground)]">{t('approval.step.agent')}</dt>
      <dd><RefName refId={step.agent_ref} /></dd>
      <dt className="text-[var(--muted-foreground)]">{t('approval.step.action')}</dt>
      <dd>{step.action ? <StepAction action={step.action} /> : <span className="text-[var(--muted-foreground)]">{t('approval.step.noAction')}</span>}</dd>
      {(step.corpus_refs ?? []).length > 0 && (
        <>
          <dt className="text-[var(--muted-foreground)]">{t('approval.step.corpora')}</dt>
          <dd className="flex flex-wrap gap-1">{(step.corpus_refs ?? []).map((ref) => <span key={ref} className="badge amber mono">{ref}</span>)}</dd>
        </>
      )}
    </dl>
  );
}

/**
 * Effect gọi tool ghi (Spec 022): connector, tool, mức rủi ro và **đúng đối số** sẽ gửi (payload.fields của
 * canonical payload đã bind digest). Không có URL, địa chỉ máy chủ connector hay credential: người duyệt không cần, và địa
 * chỉ nội bộ không lộ ra ngoài trang quản trị.
 */
function ToolEffectDetails({ tool, args }: { tool: ToolEffect; args: Record<string, unknown> }) {
  const { t } = useTranslation();
  const entries = Object.entries(args);
  return (
    <section aria-label={t('approval.toolEffect.title')}
      className="rounded-lg border border-[var(--red)]/30 bg-[var(--sidebar)] p-3 space-y-2">
      <h4 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-[var(--red)]">
        {t('approval.toolEffect.title')}
        <span className="badge red" data-testid="tool-effect-tier">{tool.risk_tier}</span>
      </h4>
      <p className="text-xs text-[var(--muted-foreground)]">{t('approval.toolEffect.intro')}</p>
      {/* Id connector/tool dài (vd. `google-workspace.sheets_values_batch_update`) xuống dòng thay vì tràn trên điện thoại. */}
      <dl className="grid grid-cols-[minmax(0,130px),minmax(0,1fr)] gap-x-3 gap-y-1.5">
        <dt className="text-[var(--muted-foreground)]">{t('approval.toolEffect.connector')}</dt>
        <dd className="mono break-all">{tool.connector_id ?? tool.connector}</dd>
        <dt className="text-[var(--muted-foreground)]">{t('approval.toolEffect.tool')}</dt>
        <dd className="mono break-all">{tool.tool_id}</dd>
        <dt className="text-[var(--muted-foreground)]">{t('approval.toolEffect.remoteTool')}</dt>
        <dd className="mono break-all">{tool.remote_tool}</dd>
      </dl>
      {tool.preview && <ToolWritePreview preview={tool.preview} />}
      <div>
        <h5 className="mb-1 text-xs font-semibold text-[var(--muted-foreground)]">{t('approval.toolEffect.args')}</h5>
        {entries.length === 0 ? (
          <p className="text-[var(--muted-foreground)]">{t('approval.toolEffect.noArgs')}</p>
        ) : (
          <table className="w-full text-xs" aria-label={t('approval.toolEffect.args')}>
            <tbody>
              {entries.map(([name, value]) => (
                <tr key={name} className="border-t border-[var(--border)]">
                  {/* Tên đối số giữ nguyên một dòng (break-all ở cả hai cột làm bảng chia tên từng chữ trên điện thoại);
                      giá trị xuống dòng ở khoảng trắng, chỉ cắt giữa chữ khi một chữ dài hơn cả cột (URL, id). */}
                  <th scope="row" className="whitespace-nowrap py-1 pr-3 text-left align-top font-medium mono">{name}</th>
                  <td className="py-1 mono [overflow-wrap:anywhere]">{JSON.stringify(value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}

type ToolWritePreviewData = NonNullable<ToolEffect['preview']>;
type ToolWriteSpend = NonNullable<ToolWritePreviewData['spend']>;
const PREVIEW_KINDS = new Set(['format', 'note', 'insert_rows']);
// Ô/vùng của Sheets (`B4`, `A1:C3`, dòng `5:6`): cột "Ô"; connector khác (bài đăng, chiến dịch…) dùng cột "Mục".
const SHEET_CELL = /^([A-Z]{1,3}\d+(:[A-Z]{1,3}\d+)?|\d+:\d+)$/;

/**
 * Bản xem trước (dry-run) của tool ghi do máy chủ trả lúc đề xuất (Spec 032 §3): diff trước → sau (theo ô với Sheets,
 * theo mục với connector khác), ô công thức bị ghi đè, cảnh báo, lý do máy chủ sẽ từ chối, ai nhìn thấy kết quả,
 * khoản chi cam kết của lệnh quảng cáo (Spec 132) và link mở nội dung (chỉ https; tab mới). Dữ liệu của máy chủ: chỉ
 * hiển thị, không phải kết quả đã ghi.
 */
function ToolWritePreview({ preview }: { preview: ToolWritePreviewData }) {
  const { t, i18n } = useTranslation();
  if (preview.status === 'unavailable') {
    return (
      <p className="text-xs text-[var(--muted-foreground)]" data-testid="tool-preview-unavailable">
        {/* Tool không có bản xem trước không phải lỗi: câu thường, không có mã. Lỗi khác giữ mã để báo hỗ trợ. */}
        {preview.code === 'preview_not_supported'
          ? t('approval.toolEffect.preview.notSupported')
          : t('approval.toolEffect.preview.unavailable', { code: preview.code ?? '' })}
      </p>
    );
  }
  const changes = preview.changes ?? [];
  const kindLabel = (kind: string | null | undefined) =>
    kind && PREVIEW_KINDS.has(kind) ? t(`approval.toolEffect.preview.kinds.${kind}`) : null;
  const sheet = Boolean(preview.sheet) || (changes.length > 0 && changes.every((change) => SHEET_CELL.test(change.cell)));
  return (
    <section aria-label={t('approval.toolEffect.preview.title')} data-testid="tool-preview" className="space-y-1.5">
      <h5 className="text-xs font-semibold text-[var(--muted-foreground)]">{t('approval.toolEffect.preview.title')}</h5>
      <p className="text-xs text-[var(--muted-foreground)]">{t('approval.toolEffect.preview.intro')}</p>
      {preview.summary && <p className="text-2xs">{preview.summary}</p>}
      {preview.target && (
        <p className="text-xs">
          {t(sheet ? 'approval.toolEffect.preview.target' : 'approval.toolEffect.preview.targetGeneric')}:{' '}
          <span className="mono">{preview.target}</span>
          {preview.name ? <> · {preview.name}</> : null}
        </p>
      )}
      {preview.link && /^https:\/\//i.test(preview.link) && (
        <p className="text-xs">
          <a href={preview.link} target="_blank" rel="noopener noreferrer" className="underline break-all"
            data-testid="tool-preview-link">{t('approval.toolEffect.preview.link')}</a>
        </p>
      )}
      {preview.visibility && (
        <p className="text-xs" data-testid="tool-preview-visibility">
          <span className="font-medium">{t('approval.toolEffect.preview.visibility')}:</span> {preview.visibility}
        </p>
      )}
      {preview.spend && <PreviewSpend spend={preview.spend} />}
      {preview.blocked && (
        <p role="alert" className="text-xs text-[var(--red)]" data-testid="tool-preview-blocked">
          {preview.blocked.code === 'spend_cap_exceeded' && preview.spend?.cai_monthly_cap != null
            ? t('approval.toolEffect.preview.blockedSpendCap', {
              amount: formatMoney(preview.spend.cai_monthly_cap, preview.spend.currency, i18n.language) })
            : t('approval.toolEffect.preview.blocked', { code: preview.blocked.code, message: preview.blocked.message })}
        </p>
      )}
      {(preview.warnings ?? []).map((warning) => (
        <p key={warning} className="text-xs text-[var(--amber)]">{warning}</p>
      ))}
      {changes.length === 0 ? (
        <p className="text-xs text-[var(--muted-foreground)]">{t('approval.toolEffect.preview.noChanges')}</p>
      ) : (
        <table className="w-full text-xs" aria-label={t('approval.toolEffect.preview.title')}>
          <thead>
            <tr className="text-left text-[var(--muted-foreground)]">
              <th scope="col" className="py-1 pr-2 font-medium">
                {t(sheet ? 'approval.toolEffect.preview.cell' : 'approval.toolEffect.preview.field')}
              </th>
              <th scope="col" className="py-1 pr-2 font-medium">{t('approval.toolEffect.preview.before')}</th>
              <th scope="col" className="py-1 font-medium">{t('approval.toolEffect.preview.after')}</th>
            </tr>
          </thead>
          <tbody>
            {changes.map((change) => (
              <tr key={`${change.cell}-${change.kind ?? 'value'}`} className="border-t border-[var(--border)] align-top">
                <th scope="row" className="py-1 pr-2 text-left font-medium mono">
                  {change.cell}
                  {kindLabel(change.kind) && <span className="ml-1 text-[var(--muted-foreground)]">({kindLabel(change.kind)})</span>}
                </th>
                <td className="py-1 pr-2 [overflow-wrap:anywhere]">
                  <span className="line-through decoration-[var(--red)]/60">{change.before}</span>
                  {change.before_formula && (
                    <div className="text-[var(--amber)]">
                      {t('approval.toolEffect.preview.formula')}: <span className="mono">{change.before_formula}</span>
                    </div>
                  )}
                </td>
                <td className="py-1 [overflow-wrap:anywhere]">
                  {change.after}
                  {change.value_after && (
                    <div className="text-[var(--muted-foreground)]">
                      {t('approval.toolEffect.preview.valueAfter')}: {change.value_after}
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {preview.changes_truncated && (
        <p className="text-xs text-[var(--muted-foreground)]">
          {t('approval.toolEffect.preview.truncated', { shown: changes.length, total: preview.changes_total })}
        </p>
      )}
    </section>
  );
}

/** Khoản chi cam kết nếu duyệt (Spec 132 §4): ngân sách ngày hoặc trọn đời, trần ước tính một tháng, trần của tài khoản. */
function PreviewSpend({ spend }: { spend: ToolWriteSpend }) {
  const { t, i18n } = useTranslation();
  const money = (amount: number) => formatMoney(amount, spend.currency, i18n.language);
  const lines = [
    spend.daily_budget != null && t('approval.toolEffect.preview.spend.daily', { amount: money(spend.daily_budget) }),
    spend.lifetime_budget != null && t('approval.toolEffect.preview.spend.lifetime', { amount: money(spend.lifetime_budget) }),
    spend.monthly_max != null && t('approval.toolEffect.preview.spend.monthlyMax', { amount: money(spend.monthly_max) }),
    spend.account_spend_cap != null && t('approval.toolEffect.preview.spend.cap', { amount: money(spend.account_spend_cap) }),
    spend.amount_spent != null && t('approval.toolEffect.preview.spend.spent', { amount: money(spend.amount_spent) }),
    spend.cai_monthly_cap != null && t('approval.toolEffect.preview.spend.caiCap', { amount: money(spend.cai_monthly_cap) }),
  ].filter((line): line is string => Boolean(line));
  return (
    <div role="group" aria-label={t('approval.toolEffect.preview.spend.title')} data-testid="tool-preview-spend"
      className="space-y-0.5 rounded-md border border-[var(--amber)]/40 bg-[var(--amber)]/5 p-2 text-xs">
      <p className="font-semibold">{t('approval.toolEffect.preview.spend.title')}</p>
      {spend.ad_account_id && (
        <p className="text-[var(--muted-foreground)]">
          {t('approval.toolEffect.preview.spend.account')}: <span className="mono">{spend.ad_account_id}</span>
        </p>
      )}
      {lines.map((line) => <p key={line}>{line}</p>)}
      {spend.note && <p className="text-[var(--muted-foreground)]">{spend.note}</p>}
    </div>
  );
}

/** Ứng viên người nhận platform giải từ role (Spec 009 §4); đánh dấu người được đề xuất. */
function Candidates({ candidates, recipient }: { candidates: string[]; recipient: string }) {
  const { t } = useTranslation();
  const { members } = useDirectory();
  return (
    <section aria-label={t('approval.candidates')}>
      <h4 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
        {t('approval.candidates')}
      </h4>
      {candidates.length === 0 ? (
        <p className="text-[var(--muted-foreground)]">{t('approval.noCandidates')}</p>
      ) : (
        <ul className="space-y-1">
          {candidates.map((ref) => {
            const member = members.get(ref);
            return (
              // Cột quyết định hẹp (320px): tên chiếm trọn dòng đầu, badge xuống dòng dưới — không cắt tên.
              <li key={ref} className={`flex flex-wrap items-center gap-x-1.5 gap-y-1 rounded-md border px-2 py-1.5 ${
                ref === recipient ? 'border-[var(--selected)] bg-[var(--selected-soft)]' : 'border-[var(--border)]'}`}>
                <RefName refId={ref} className="min-w-0 basis-full" />
                {member && (
                  <span className={`badge ${member.availability === 'available' ? 'green' : ''}`}>
                    {t(member.availability === 'available' ? 'common.available' : 'common.unavailable')}
                  </span>
                )}
                {ref === recipient && <span className="badge info">{t('approval.chosen')}</span>}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

/**
 * Màn duyệt: hiển thị **canonical payload đầy đủ** (đúng nội dung effect sẽ chạy, không phải tóm tắt)
 * rồi ghi quyết định kèm proposal_revision + expected_version. Sau khi duyệt, theo dõi
 * `GET /approvals/{id}/effect?revision=` vì "approved" chưa có nghĩa là đã chuyển việc xong.
 */
export const ApprovalPanel: React.FC<ApprovalPanelProps> = ({ proposalId, devUser, onClose, onAccepted }) => {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const humanize = useHumanizeRefs();
  const { reload: reloadDirectory } = useDirectory();
  const approval = useApiResource(
    (signal) => getApproval(proposalId, { devUser, signal }),
    [proposalId, devUser]
  );

  // Không chọn sẵn: duyệt là quyết định có hệ quả, người duyệt phải tự chọn trước khi gửi.
  const [choice, setChoice] = useState<DecisionChoice | null>(null);
  const [comment, setComment] = useState('');
  const [alwaysAllowSite, setAlwaysAllowSite] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [decisionError, setDecisionError] = useState<ApiError | null>(null);
  const [commentError, setCommentError] = useState<string | null>(null);
  const [receipt, setReceipt] = useState<DecisionReceipt | null>(null);
  // Spec 167: sửa bản nháp (§6) và "Luôn cho phép" (§5); chỉ đi cùng quyết định Duyệt.
  const [editing, setEditing] = useState(false);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [alwaysAllow, setAlwaysAllow] = useState(false);
  const [ruleText, setRuleText] = useState('');

  const [handoff, setHandoff] = useState<EffectView | null>(null);
  const [handoffError, setHandoffError] = useState<ApiError | null>(null);
  const [handoffPolling, setHandoffPolling] = useState(false);
  const [handoffExhausted, setHandoffExhausted] = useState(false);
  const [handoffAttempt, setHandoffAttempt] = useState(0);

  const view = approval.data;
  const reloadApproval = approval.reload;

  const dialogRef = useRef<HTMLDivElement>(null);
  useDialogFocus(dialogRef, { active: true, onEscape: onClose });

  const submit = useCallback(async () => {
    if (!view || !choice) return;
    if (choice === 'revise' && !comment.trim()) {
      setCommentError(t('approval.panel.commentRequiredError'));
      return;
    }
    setCommentError(null);
    setDecisionError(null);
    setSubmitting(true);
    const changed = choice === 'approve' ? changedEdits(view.editable_fields ?? [], edits) : {};
    const allow = choice === 'approve' && alwaysAllow && view.rule_offer;
    try {
      // Spec 173 §6: "Luôn cho phép site này trên máy này" ghi trước khi duyệt; lỗi thì vẫn duyệt cho phiên này.
      const step = view.kind === 'step' ? view.step?.computer : null;
      if (choice === 'approve' && alwaysAllowSite && step?.reason === 'device_site' && step.device_id && step.domain) {
        try {
          await addComputerDeviceSite(step.device_id, step.domain, { devUser });
        } catch (cause) {
          toastApiError(asApiError(cause));
        }
      }
      const result = await postDecision(
        proposalId,
        {
          proposal_revision: view.revision,
          expected_version: view.version,
          choice,
          comment: comment.trim() ? comment.trim() : null,
          ...(Object.keys(changed).length > 0 ? { edits: changed } : {}),
          ...(allow ? { always_allow: { text: ruleText.trim() || null } } : {}),
        },
        { devUser }
      );
      setReceipt(result);
      // Đọc lại phiếu: chip trạng thái ở đầu thẻ theo server, không đứng ở "Chờ duyệt" sau khi đã quyết định.
      reloadApproval();
      onAccepted?.(view.run_id, view.revision);
      // Chỉ effect có bản ghi chuyển việc; duyệt giao việc/một bước chạy tiếp trong run.
      if (choice === 'approve' && (view.kind ?? 'effect') === 'effect') {
        setHandoffPolling(true);
        setHandoffExhausted(false);
        setHandoffAttempt(0);
      }
    } catch (cause) {
      const failure = asApiError(cause);
      setDecisionError(failure);
      // Lỗi duyệt → toast đỏ; lỗi lịch có khối hướng dẫn riêng, 409 giữ thêm nút tải bản mới nhất ngay tại thẻ.
      if (!calendarErrorCode(failure.code)) toastApiError(failure);
    } finally {
      setSubmitting(false);
    }
  }, [choice, comment, alwaysAllowSite, devUser, proposalId, view, onAccepted, reloadApproval, t, edits, alwaysAllow, ruleText]);

  // Theo dõi handoff sau khi duyệt: pending/waiting_access chưa phải thành công (Spec 004 §3).
  useEffect(() => {
    if (!handoffPolling || !view) return;
    let active = true;
    const controller = new AbortController();

    const run = async () => {
      try {
        const result = await getEffect(proposalId, view.revision, {
          devUser,
          signal: controller.signal,
        });
        if (!active) return;
        setHandoff(result);
        setHandoffError(null);
        // `unconfirmed` (effect tool, Spec 022) là trạng thái cuối: platform không tự gọi lại.
        if (result.status === 'succeeded' || result.status === 'failed' || result.status === 'unconfirmed') {
          setHandoffPolling(false);
          // Template version mới có thể thêm agent hay đổi quyền: tải lại danh bạ để thanh bên và Tổng quan thấy ngay.
          if (result.status === 'succeeded' && view.template_update) reloadDirectory();
          return;
        }
      } catch (cause) {
        if (!active || controller.signal.aborted) return;
        // 404 nghĩa là effect chưa được worker tạo; vẫn tiếp tục chờ trong hạn mức polling.
        if (cause instanceof ApiError && cause.kind !== 'not_found') {
          setHandoffError(cause);
          setHandoffPolling(false);
          return;
        }
      }
      if (!active) return;
      if (handoffAttempt + 1 >= POLL_MAX_ATTEMPTS) {
        setHandoffPolling(false);
        setHandoffExhausted(true);
        return;
      }
      timer = window.setTimeout(() => {
        if (active) setHandoffAttempt((value) => value + 1);
      }, POLL_INTERVAL_MS);
    };

    let timer = 0;
    void run();
    return () => {
      active = false;
      controller.abort();
      if (timer) window.clearTimeout(timer);
    };
  }, [handoffPolling, handoffAttempt, proposalId, devUser, view]);

  // Vừa gửi quyết định: trạng thái phiếu lấy từ biên nhận (phiếu đã đổi trạng thái), không đợi đọc lại.
  const status = receipt?.status ?? view?.status;
  // Chỉ yêu cầu còn chờ mới "quá hạn"; yêu cầu đã có quyết định không hiện cảnh báo hạn màu đỏ.
  const expired = view ? status === 'pending' && new Date(view.expires_at).getTime() < Date.now() : false;
  const decided = receipt !== null;
  const canDecide = Boolean(view) && !decided && view?.status === 'pending' && !expired;

  const kind: ApprovalKind = view?.kind ?? 'effect';
  // Bước máy tính (Spec 171 §3/§5, Spec 172 §3): thẻ riêng và nhãn lựa chọn theo loại bước (duyệt/xong, từ chối/bỏ qua).
  const computerStep = kind === 'step' ? view?.step?.computer ?? null : null;
  const choices = computerStep ? computerChoices(computerStep) : CHOICES;
  const choiceText = (value: string, part: 'label' | 'hint') =>
    t(computerStep ? computerChoiceKey(computerStep, value, part) : `approval.choice.${value}.${part}`);
  const payload = (view?.canonical_payload ?? {}) as unknown as EffectPayload;
  const observations = payload.observations ?? [];
  const hypotheses = payload.hypotheses ?? [];
  const limitations = payload.limitations ?? [];
  const recipient = view ? refDisplay(view.recipient_ref) : null;
  const toolEffect = view?.tool_effect ?? null;
  const editableFields = view?.editable_fields ?? [];
  const meeting = calendarAction(toolEffect);
  // Spec 057 §5: lỗi của luồng họp (khi gửi quyết định hoặc khi effect chạy) có thông báo dễ hiểu riêng.
  const decisionCalendarError = calendarErrorCode(decisionError?.code);
  const effectCalendarError = meeting ? calendarErrorCode(handoffError?.code, handoff?.reason, handoff?.result_status) : null;
  const sideHeading = 'mb-1.5 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]';

  // Bố cục: header (tiêu đề phiếu, trạng thái, hạn) · thân hai cột — trái là nội dung đề xuất để đọc,
  // phải là người nhận + quyết định — mỗi cột tự cuộn · footer dính đáy với nút gửi quyết định.
  // Màn hẹp: một cột, cả thân cuộn chung. Nút "Đóng" ở header phải đứng đầu (e2e bấm `.first()`).
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--backdrop)] p-4">
      <div
        ref={dialogRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-label={t('approval.panel.title')}
        className="flex max-h-[calc(100vh-2rem)] w-full max-w-5xl flex-col overflow-hidden rounded-2xl border border-[var(--border)] bg-[var(--background)] shadow-2xl focus:outline-none"
      >
        <header className="flex-none space-y-2 border-b border-[var(--border)] bg-[var(--sidebar)] px-5 py-4">
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-[var(--muted-foreground)]">
              <MorphIcon icon={ShieldCheck} size={16} className="text-[var(--decide)]" />
              <h2 className="text-xs font-semibold">{t('approval.panel.title')}</h2>
            </div>
            <button type="button" onClick={onClose} className="icon-button" aria-label={t('common.close')}>
              <MorphIcon icon={X} size={16} />
            </button>
          </div>
          {view && (
            <>
              <h3 className="text-base font-semibold leading-snug text-[var(--foreground)]">{humanize(stripCitations(payload.title ?? ''))}</h3>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs">
                <span className="flex items-center gap-1.5">
                  <span className="badge purple" data-testid="approval-kind">{t(`approval.kind.${kind}`)}</span>
                  <span className="badge" data-testid="approval-status">{proposalStatusLabel(status ?? view.status)}</span>
                </span>
                <span className={expired ? 'font-medium text-[var(--red)]' : 'text-[var(--muted-foreground)]'}>
                  {t('approval.panel.expires', { time: formatDateTime(view.expires_at) })}
                  {expired ? t('approval.panel.overdue') : ''}
                </span>
              </div>
            </>
          )}
        </header>

        {!view && (
          <div className="p-5 text-xs">
            {approval.loading && <LoadingRegion loading label={t('approval.panel.loading')} />}
            {approval.error && <ApiErrorBanner error={approval.error} onRetry={approval.reload} />}
          </div>
        )}

        {view && (
          <div className="grid min-h-0 flex-1 overflow-y-auto text-xs md:grid-cols-[minmax(0,1fr)_320px] md:overflow-hidden">
            <div aria-label={t('approval.panel.content')} className="min-w-0 space-y-4 p-5 md:overflow-y-auto">
              {computerStep && view.step ? (
                <ComputerStepCard step={computerStep} agentRef={view.step.agent_ref} devUser={devUser} pending={canDecide}
                  alwaysAllow={alwaysAllowSite} onAlwaysAllowChange={setAlwaysAllowSite} />
              ) : kind === 'step' && view.step ? (
                <StepDetails step={view.step} />
              ) : kind === 'plan' && view.plan ? (
                <PlanDetails plan={view.plan} />
              ) : (
                // Nội dung agent viết, hiển thị nguyên văn; cỡ chữ và giãn dòng kiểu văn bản đọc (không phải bảng dữ liệu).
                <Markdown className="max-w-[68ch] text-sm leading-7 text-[var(--foreground)]">{payload.summary}</Markdown>
              )}

              {canDecide && editableFields.length > 0 && (editing ? (
                <DraftEditor fields={editableFields} edits={edits} disabled={submitting} hasPreview={Boolean(toolEffect?.preview)}
                  onChange={(path, value) => setEdits((current) => ({ ...current, [path]: value }))}
                  onDiscard={() => { setEdits({}); setEditing(false); }} />
              ) : (
                <button type="button" className="btn ghost text-xs" onClick={() => setEditing(true)}>
                  {t('approval.edit.open')}
                </button>
              ))}
              {view.edited && view.edited.fields.length > 0 && <EditedSummary edited={view.edited} fields={editableFields} />}

              {meeting && <MeetingEffectCard action={meeting} args={(payload.fields ?? {}) as Record<string, unknown>} />}
              {toolEffect && <ToolEffectDetails tool={toolEffect} args={payload.fields ?? {}} />}
              {view.template_update && <TemplateUpdateCard update={view.template_update} />}

              {kind !== 'step' && payload.requested_followup && payload.requested_followup !== payload.summary && (
                <div className="rounded-lg border border-[var(--amber)]/30 bg-[var(--amber-soft)] p-3">
                  <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--amber)]">
                    {t('approval.panel.followup')}
                  </p>
                  <Markdown className="max-w-[68ch] text-sm leading-6 text-[var(--foreground)]">{payload.requested_followup}</Markdown>
                </div>
              )}

              {(observations.length > 0 || hypotheses.length > 0 || limitations.length > 0) && (
                <Disclosure label={t('approval.panel.analysis')}>
                  <div className="space-y-3">
                    {observations.length > 0 && (
                      <div>
                        <h4 className={sideHeading}>{t('approval.panel.observations')}</h4>
                        <ul className="list-disc space-y-1 pl-4">
                          {observations.map((item, index) => <li key={index}>{item.statement}</li>)}
                        </ul>
                      </div>
                    )}
                    {hypotheses.length > 0 && (
                      <div>
                        <h4 className={sideHeading}>{t('approval.panel.hypotheses')}</h4>
                        <ul className="list-disc space-y-1.5 pl-4">
                          {hypotheses.map((item, index) => (
                            <li key={index}>
                              <p>{item.statement}</p>
                              <p className="text-[var(--muted-foreground)]">{t('approval.panel.basis', { text: item.basis })}</p>
                              <p className="text-[var(--muted-foreground)]">{t('approval.panel.needsVerification', { text: item.needs_verification })}</p>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {limitations.length > 0 && (
                      <div>
                        <h4 className={sideHeading}>{t('approval.panel.limitations')}</h4>
                        <ul className="list-disc space-y-1 pl-4">
                          {limitations.map((item, index) => <li key={index}>{item}</li>)}
                        </ul>
                      </div>
                    )}
                  </div>
                </Disclosure>
              )}

              <MessageSources sources={view.source_refs} devUser={devUser} collapsed={false} />

              <Disclosure label={t('approval.panel.technical')}>
                <dl className="grid grid-cols-2 gap-x-4 gap-y-2">
                  <dt className="text-[var(--muted-foreground)]">Proposal</dt>
                  <dd className="mono break-all">{proposalId}</dd>

                  <dt className="text-[var(--muted-foreground)]">{t('approval.panel.action')}</dt>
                  <dd className="mono">{view.action}</dd>

                  <dt className="text-[var(--muted-foreground)]">{t('approval.panel.approver')}</dt>
                  <dd className="mono">{view.approver_ref}</dd>

                  <dt className="text-[var(--muted-foreground)]">Revision / version</dt>
                  <dd className="mono">
                    r{view.revision} · v{view.version}
                  </dd>

                  <dt className="text-[var(--muted-foreground)]">Run</dt>
                  <dd className="mono break-all">{view.run_id}</dd>

                  <dt className="text-[var(--muted-foreground)]">{t('approval.panel.digest')}</dt>
                  <dd className="mono break-all">{view.content_digest}</dd>

                  {view.effect_ref && (
                    <>
                      <dt className="text-[var(--muted-foreground)]">Effect</dt>
                      <dd className="mono break-all">{view.effect_ref}</dd>
                    </>
                  )}
                </dl>
              </Disclosure>
            </div>

            <aside
              aria-label={t('approval.panel.decision')}
              // `decide-aside`: Style 3 Mực tô cột quyết định màu cam nhạt khi bạn được quyết định (styles.css).
              className={`min-w-0 space-y-5 border-t border-[var(--border)] bg-[var(--sidebar)] p-5 md:overflow-y-auto md:border-l md:border-t-0 ${
                canDecide ? 'decide-aside' : ''}`}
            >
              {kind !== 'step' && kind !== 'plan' && !toolEffect && recipient && (
                <section aria-label={t(kind === 'assignment' ? 'approval.panel.assignTo' : 'approval.panel.handoffTo')}>
                  <p className="flex flex-wrap items-center gap-1.5 text-[var(--muted-foreground)]">
                    <span>{t(kind === 'assignment' ? 'approval.panel.proposeAssign' : 'approval.panel.proposeHandoff')}</span>
                    <RefAvatar refId={view.recipient_ref} size="tiny" />
                    <span className="font-medium text-[var(--foreground)]" title={view.recipient_ref}>{recipient.label}</span>
                    <span>{t('approval.panel.toHandle')}</span>
                  </p>
                </section>
              )}

              {kind !== 'step' && (view.candidates ?? []).length > 0 && (
                <Candidates candidates={view.candidates ?? []} recipient={view.recipient_ref} />
              )}

              {/* Mã loại effect (`task_assign`…) chỉ nằm trong "Chi tiết kỹ thuật"; cột quyết định nói việc sẽ xảy ra. */}
              {!canDecide && !receipt && (
                <p className="flex flex-wrap items-center gap-1.5 text-[var(--muted-foreground)]">
                  {expired && view.status === 'pending' ? t('approval.panel.expiredCannotDecide') : (
                    <>{t('approval.panel.status')} <span className={`badge ${STATUS_BADGE_TONE[view.status]}`}>{proposalStatusLabel(view.status)}</span></>
                  )}
                </p>
              )}

              {canDecide && <AutoReviewNote review={view.auto_review} />}

              {canDecide && (
                <fieldset className="space-y-2">
                  <legend className={sideHeading}>{t('approval.panel.decision')}</legend>
                  {choices.map((value) => (
                    <label
                      key={value}
                      className={`block rounded-lg border p-2.5 cursor-pointer transition-colors ${
                        choice === value
                          ? 'border-[var(--selected)] bg-[var(--selected-soft)]'
                          : 'border-[var(--border)] bg-[var(--background)] hover:bg-[var(--secondary)]'
                      }`}
                    >
                      <span className="flex items-center gap-2 font-medium">
                        <input
                          type="radio"
                          name="decision-choice"
                          value={value}
                          checked={choice === value}
                          onChange={() => setChoice(value)}
                        />
                        {choiceText(value, 'label')}
                      </span>
                      <span className="mt-1 block text-xs text-[var(--muted-foreground)]">
                        {choiceText(value, 'hint')}
                      </span>
                    </label>
                  ))}

                  {choice === 'approve' && (
                    <AlwaysAllowOption offer={view.rule_offer} blocked={view.rule_offer_blocked} checked={alwaysAllow}
                      text={ruleText} disabled={submitting}
                      onToggle={(on) => { setAlwaysAllow(on); if (on && !ruleText) setRuleText(view.rule_offer?.text ?? ''); }}
                      onText={setRuleText} />
                  )}

                  <div className="pt-1">
                    <label className="mb-1 block font-medium" htmlFor="decision-comment">
                      {t('approval.panel.comment')} {t(choice === 'revise' ? 'approval.panel.commentRequired' : 'approval.panel.commentOptional')}
                    </label>
                    <textarea
                      id="decision-comment"
                      rows={3}
                      value={comment}
                      onChange={(event) => setComment(event.target.value)}
                      className="control w-full resize-none"
                    />
                    {commentError && (
                      <p role="alert" className="mt-1 text-xs text-[var(--red)]">
                        {commentError}
                      </p>
                    )}
                  </div>

                  {decisionError && (decisionCalendarError || decisionError.kind === 'conflict') && (
                    <div className="space-y-2">
                      {decisionCalendarError && <div role="alert"><CalendarErrorNotice code={decisionCalendarError} /></div>}
                      {decisionError.kind === 'conflict' && (
                        <button type="button" className="btn ghost text-xs" onClick={approval.reload}>
                          {t('approval.panel.reloadLatest')}
                        </button>
                      )}
                    </div>
                  )}
                </fieldset>
              )}

              {receipt && (
                <div className="space-y-2">
                  <p className="font-medium">
                    <Trans
                      i18nKey="approval.panel.received"
                      values={{ choice: choiceText(receipt.choice, 'label'), revision: receipt.proposal_revision }}
                      components={{ b: <span className="font-semibold" /> }}
                    />
                  </p>
                  <p className="text-xs text-[var(--muted-foreground)]">
                    {t('approval.panel.receivedNote')}
                  </p>

                  {receipt.choice === 'approve' && kind === 'effect' && (
                    <div className="space-y-1.5 rounded-lg border border-[var(--border)] bg-[var(--background)] p-3">
                      <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">
                        {toolEffect ? t('approval.toolEffect.statusTitle') : t('approval.panel.handoffTitle')}
                      </h3>
                      {handoff ? (
                        <>
                          <span className={`status ${HANDOFF_STATUS_TONE[handoff.status]}`}>
                            <span className="dot" />
                            <span>{effectStatusLabel(handoff.status, Boolean(toolEffect))}</span>
                          </span>
                          {handoff.status === 'unconfirmed' && (
                            <p role="alert" className="text-xs text-[var(--amber)]">{t('approval.toolEffect.unconfirmed')}</p>
                          )}
                          {handoff.call_id && (
                            <p className="text-xs text-[var(--muted-foreground)]">
                              {t('approval.toolEffect.callId')}: <span className="mono">{handoff.call_id}</span>
                              {handoff.result_digest && (
                                <> · {t('approval.toolEffect.resultDigest')}: <span className="mono break-all">{handoff.result_digest}</span></>
                              )}
                            </p>
                          )}
                          {handoff.reason === 'spend_cap_exceeded' && toolEffect ? (
                            <p role="alert" className="text-xs text-[var(--red)]">{t('approval.toolEffect.spendCapRefused')}</p>
                          ) : handoff.reason && (
                            <p className="text-xs text-[var(--muted-foreground)]">
                              {t('approval.panel.reason', { reason: handoff.reason })}
                            </p>
                          )}
                          {handoff.task_ref && (
                            <p className="text-xs text-[var(--muted-foreground)]">
                              {t('approval.panel.taskCreated')} <span className="mono">{handoff.task_ref}</span>
                            </p>
                          )}
                        </>
                      ) : handoffPolling ? (
                        <ApiLoading label={t('approval.panel.waitingWorker')} />
                      ) : (
                        <p className="text-xs text-[var(--muted-foreground)]">
                          {t('approval.panel.noHandoff')}
                        </p>
                      )}
                      {effectCalendarError && <CalendarErrorNotice code={effectCalendarError} />}
                      {handoffError && !effectCalendarError && <ApiErrorBanner error={handoffError} />}
                      {handoffExhausted && (
                        <div className="space-y-1">
                          <p role="alert" className="text-xs text-[var(--amber)]">
                            {t('approval.panel.pollExhausted', { count: POLL_MAX_ATTEMPTS })}
                          </p>
                          <button
                            type="button"
                            className="btn ghost text-xs"
                            onClick={() => {
                              setHandoffExhausted(false);
                              setHandoffAttempt(0);
                              setHandoffPolling(true);
                            }}
                          >
                            {t('approval.panel.keepPolling')}
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </aside>
          </div>
        )}

        {view && (
          <footer className="flex flex-none items-center justify-end gap-2 border-t border-[var(--border)] px-5 py-3">
            <button type="button" onClick={onClose} className="btn ghost text-xs">
              {t('common.close')}
            </button>
            {canDecide && (
              <button
                type="button"
                onClick={() => void submit()}
                disabled={submitting || !choice}
                className="btn decide text-xs"
              >
                {submitting ? t('approval.panel.submitting')
                  : !choice ? t('approval.panel.submitPick')
                  : t(computerStep ? computerChoiceKey(computerStep, choice, 'submit') : `approval.panel.submitChoice.${choice}`)}
              </button>
            )}
          </footer>
        )}
      </div>
    </div>
  );
};
