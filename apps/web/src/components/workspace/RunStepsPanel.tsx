import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import i18n from '../../i18n';
import type { AgentThreadSummary, Message, RunView } from '../../api/client';
import { MorphIcon } from '../common/MorphIcon';
import { Bot, ChevronDown, FileJson, FileSpreadsheet, FileText, Link } from 'lucide';
import { Steps, type StepItem } from '../common/Steps';
import { useRefDisplay } from './identityDisplay';
import { ChildResultRows } from './AgentThreads';
import { PlanProgress, planProgressMeta, runTreeKey, useRunPlan } from './PlanCard';

/** Run gốc và toàn bộ run con theo thứ tự duyệt cây; chặn vòng lặp child_refs. */
export function collectRuns(run: RunView, runs: Record<string, RunView>, ancestors: string[] = []): RunView[] {
  if (ancestors.includes(run.run_id)) return [];
  const children = run.child_refs.flatMap((id) =>
    runs[id] ? collectRuns(runs[id], runs, [...ancestors, run.run_id]) : []
  );
  return [run, ...children];
}

/**
 * Các giai đoạn của yêu cầu: coordinator nhận việc → từng run con → coordinator tổng hợp.
 * `activeStep` là giai đoạn đầu tiên chưa xong; mọi trạng thái trong Steps suy ra từ chỉ số này.
 * Run con chạy song song vẫn được xếp tuần tự, nên run con sau có thể hiện "chưa bắt đầu" dù đã chạy.
 */
export function buildStages(
  rootRun: RunView,
  runs: Record<string, RunView>,
  messageByRunId: Map<string, Message>,
  nameOf: (ref: string) => string = (ref) => ref,
  t: TFunction = i18n.t,
) {
  const runStatus = (status: RunView['status']) => t(`labels.runStatus.${status}`);
  const waitReason = (reason: NonNullable<RunView['wait_reason']>) => t(`labels.waitReason.${reason}`);
  const children = collectRuns(rootRun, runs).filter((run) => run.run_id !== rootRun.run_id);
  const stages: (StepItem & { done: boolean })[] = [
    {
      key: 'accepted',
      label: t('conversation.sidePanel.stageAccepted'),
      description: rootRun.status === 'queued' ? runStatus('queued') : nameOf(rootRun.agent_ref),
      done: rootRun.status !== 'queued',
    },
    ...children.map((run) => ({
      key: run.run_id,
      label: nameOf(run.agent_ref),
      description: run.status === 'succeeded'
        ? messageByRunId.get(run.run_id)?.text ?? runStatus('succeeded')
        : run.status === 'waiting_human' && run.wait_reason ? waitReason(run.wait_reason) : runStatus(run.status),
      done: run.status === 'succeeded',
    })),
    {
      key: 'conclusion',
      label: t('conversation.sidePanel.stageConclusion'),
      description: rootRun.status === 'succeeded'
        ? t('conversation.sidePanel.conclusionSent')
        : rootRun.status === 'waiting_human' && rootRun.wait_reason
          ? waitReason(rootRun.wait_reason)
          : ['failed', 'cancelled'].includes(rootRun.status) ? runStatus(rootRun.status) : null,
      done: rootRun.status === 'succeeded',
    },
  ];
  const firstOpen = stages.findIndex((stage) => !stage.done);
  return { stages, activeStep: firstOpen === -1 ? stages.length : firstOpen };
}

function fileIcon(name: string) {
  if (/\.(xlsx|xls|csv)$/i.test(name)) return FileSpreadsheet;
  if (/\.json$/i.test(name)) return FileJson;
  return FileText;
}

/**
 * Panel bên phải kiểu Claude Desktop cho yêu cầu gần nhất: Progress (cây run), Outputs
 * (output_refs của từng run) và Context (agent tham gia + nguồn tham chiếu trong message).
 *
 * Spec 042: run gốc có kế hoạch đã duyệt → Progress là các bước của kế hoạch (tên, agent, trạng thái); không có kế
 * hoạch (hoặc chưa duyệt) → các giai đoạn như cũ (nhận việc → từng run con → kết luận).
 *
 * Có kế hoạch đã duyệt thì bấm bước để mở luồng, nên Outputs bỏ dòng kết quả con (trùng nội dung luồng) và chỉ còn
 * file. Dạng giai đoạn chưa nối thẳng tới luồng nên vẫn giữ dòng kết quả con làm lối mở luồng.
 */
export function RunSidePanel({ rootRun, runs, messageByRunId, threads = [], viewer = '', onOpenThread }: {
  rootRun: RunView;
  runs: Record<string, RunView>;
  messageByRunId: Map<string, Message>;
  /** Spec 037 Q37.4: trao đổi giữa agent của yêu cầu — mỗi kết quả con một dòng trỏ tới trao đổi, không chép toàn văn. */
  threads?: AgentThreadSummary[];
  viewer?: string;
  onOpenThread?: (threadId: string) => void;
}) {
  const steps = collectRuns(rootRun, runs);
  const outputs = steps.flatMap((run) => run.output_refs.map((ref) => ({ ref, run })));
  const sources = [...new Map(
    steps.flatMap((run) => messageByRunId.get(run.run_id)?.source_refs ?? []).map((source) => [source.source_id, source])
  ).values()];
  const agents = [...new Set(steps.map((run) => run.agent_ref))];
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const nameOf = (ref: string) => refDisplay(ref).label;
  const { stages, activeStep } = buildStages(rootRun, runs, messageByRunId, nameOf, t);
  const { plan } = useRunPlan(rootRun, viewer, runTreeKey(rootRun, runs));
  const planMeta = plan ? planProgressMeta(plan) : null;
  const approvedPlan = !!plan?.approved;

  return (
    <div>
      <Section title={t('conversation.sidePanel.progress')}
        meta={plan && planMeta ? t('plan.progressMeta', planMeta) : `${Math.min(activeStep, stages.length)}/${stages.length}`}>
        {plan && approvedPlan ? (
          <PlanProgress plan={plan} onOpenThread={onOpenThread} />
        ) : (
          <Steps steps={stages} activeStep={activeStep} ariaLabel={t('conversation.sidePanel.stepsLabel')} hideLabels />
        )}
      </Section>

      <Section title={t('conversation.sidePanel.outputs')}>
        {!approvedPlan && (
          <ChildResultRows threads={threads} viewer={viewer}
            onOpenThread={onOpenThread ? (_conversationId, threadId) => onOpenThread(threadId) : undefined} />
        )}
        {outputs.length ? (
          <ul className="space-y-1">
            {outputs.map(({ ref, run }) => (
              <li key={`${run.run_id}:${ref}`} className="flex items-center gap-2.5 rounded-lg px-1.5 py-1.5 hover:bg-[var(--secondary)]">
                <span className="flex h-8 w-8 flex-none items-center justify-center rounded-md border border-[var(--border)] bg-[var(--background)] text-[var(--muted-foreground)]">
                  <MorphIcon icon={fileIcon(ref)} size={15} />
                </span>
                <div className="min-w-0">
                  <div className="truncate text-xs font-medium text-[var(--foreground)]" title={ref}>{ref}</div>
                  <div className="truncate text-xs text-[var(--muted-foreground)]">{nameOf(run.agent_ref)}</div>
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <EmptyHint icon={FileSpreadsheet} text={t('conversation.sidePanel.outputsEmpty')} />
        )}
      </Section>

      <Section title={t('conversation.sidePanel.context')} last>
        <div className="space-y-3">
          <div>
            <div className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">{t('conversation.sidePanel.participants')}</div>
            <div className="flex flex-wrap gap-1.5">
              {agents.map((agent) => (
                <span key={agent} className="inline-flex items-center gap-1 rounded-md border border-[var(--border)] px-1.5 py-0.5 text-xs text-[var(--foreground)]">
                  <MorphIcon icon={Bot} size={11} className="text-[var(--muted-foreground)]" />{nameOf(agent)}
                </span>
              ))}
            </div>
          </div>
          {sources.length ? (
            <SourceList title={t('conversation.sidePanel.sources')} count={sources.length}>
              <ul className="space-y-1">
                {sources.map((source) => (
                  <li key={source.source_id} className="flex items-start gap-2 text-xs">
                    <MorphIcon icon={Link} size={12} className="mt-0.5 flex-none text-[var(--muted-foreground)]" />
                    <div className="min-w-0">
                      <div className="break-all text-[var(--foreground)]">{source.source_id}</div>
                      <div className="text-xs text-[var(--muted-foreground)]">
                        {source.provider} · {source.source_version}{source.synthetic ? ` · ${t('conversation.sidePanel.synthetic')}` : ''}
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            </SourceList>
          ) : (
            <EmptyHint icon={Link} text={t('conversation.sidePanel.sourcesEmpty')} />
          )}
        </div>
      </Section>
    </div>
  );
}

function Section({ title, meta, last, children }: { title: string; meta?: string; last?: boolean; children: React.ReactNode }) {
  const [open, setOpen] = useState(true);
  return (
    <section className={last ? '' : 'border-b border-[var(--border)]'}>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className="flex w-full items-center gap-1.5 px-4 pb-2 pt-3.5 text-left text-sm font-semibold text-[var(--foreground)]"
      >
        {title}
        {meta && <span className="text-xs font-normal text-[var(--muted-foreground)]">{meta}</span>}
        <MorphIcon icon={ChevronDown} size={14} className={`text-[var(--muted-foreground)] transition-transform ${open ? '' : '-rotate-90'}`} />
      </button>
      {/* grid-rows 0fr↔1fr để panel co giãn mượt theo mục đang mở; inert khi thu gọn. */}
      <div className={`grid transition-[grid-template-rows] duration-200 ease-out ${open ? 'grid-rows-[1fr]' : 'grid-rows-[0fr]'}`} inert={!open}>
        <div className="min-h-0 overflow-hidden">
          <div className="px-4 pb-4">{children}</div>
        </div>
      </div>
    </section>
  );
}

/** Danh sách nguồn tham chiếu thường dài: mặc định thu gọn, tiêu đề kèm số nguồn để bấm mở. */
function SourceList({ title, count, children }: { title: string; count: number; children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className="mb-1.5 flex w-full items-center gap-1.5 text-left text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)] hover:text-[var(--foreground)]"
      >
        {title}
        <span className="font-normal normal-case">{count}</span>
        <MorphIcon icon={ChevronDown} size={12} className={`transition-transform ${open ? '' : '-rotate-90'}`} />
      </button>
      <div className={`grid transition-[grid-template-rows] duration-200 ease-out ${open ? 'grid-rows-[1fr]' : 'grid-rows-[0fr]'}`} inert={!open}>
        <div className="min-h-0 overflow-hidden">{children}</div>
      </div>
    </div>
  );
}

function EmptyHint({ icon, text }: { icon: typeof FileText; text: string }) {
  return (
    <div>
      <span className="mb-2 flex h-10 w-14 items-center justify-center rounded-lg border border-[var(--border)] text-[var(--muted-foreground)]">
        <MorphIcon icon={icon} size={18} />
      </span>
      <p className="text-xs text-[var(--muted-foreground)]">{text}</p>
    </div>
  );
}
