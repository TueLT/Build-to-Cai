/**
 * Nguồn và chi tiết dưới câu trả lời (Spec 054 §4; phản hồi vòng 2 của Project Lead, mục H). Một dòng gọn
 * "Dựa trên: <tối đa 2 nguồn cấp trên> · +N ›"; mở ra là cây hai tầng (nguồn cấp trên → nguồn đầu vào), dòng "Cách tính"
 * thay cho lần chạy code, báo cáo của agent con (mở luồng), rồi observation / giả thuyết / giới hạn (`Message.report`).
 * Không bao giờ hiện id thô ở tầng nhìn thấy: id chỉ nằm trong "Chi tiết kỹ thuật" của từng nguồn.
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { Message } from '../../api/client';
import { MorphIcon } from '../common/MorphIcon';
import { BarChart3, Calculator, ChevronDown, ChevronRight, FileText } from 'lucide';
import { SourceContent } from './MessageSources';
import { stripCitations } from './displayText';
import { buildSourceTree, type CalculationLine, type SourceNode, type SourceRefExt } from './sourceTree';
import { useRefDisplay } from './identityDisplay';
import { AgentAvatarBox, formatClock } from './MessageRow';

type Report = NonNullable<Message['report']>;

/** Báo cáo của agent con (`agent_report`): giờ báo cáo và mở luồng của việc. */
export type ReportResolver = (ref: SourceRefExt) => { time?: string | null; onOpen?: () => void } | undefined;

/** Tên tool connector cũ đọc được: "fleet_export_vehicles" → "fleet export vehicles". */
function toolLabel(tool: string): string {
  return tool.split('.').pop()!.replace(/[_-]+/g, ' ').trim();
}

function useNodeLabel(): (node: SourceNode) => string {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  return (node) => {
    if (node.kind === 'agent_report') {
      return t('basedOn.report', { name: node.ref.agent_id ? refDisplay(node.ref.agent_id).label : node.title ?? '' });
    }
    if (node.title) return node.title;
    if (node.kind === 'data') return node.tool ? t('basedOn.dataFrom', { tool: toolLabel(node.tool) }) : t('basedOn.data');
    return t('basedOn.document');
  };
}

// Mục "Dựa trên: …" (nguồn + observation/giả thuyết/giới hạn) dưới câu trả lời, ở hội thoại chính và ở panel việc/luồng:
// tạm tắt (10/10–11/10). Bật lại bằng `true`; component và dữ liệu nguồn của message giữ nguyên.
export const SHOW_ANSWER_DETAILS = false;

export function MessageDetails({ report, sources, hiddenIds = [], devUser, humanize = (text) => text, resolveReport }: {
  report?: Report | null;
  sources: Message['source_refs'];
  hiddenIds?: readonly string[];
  devUser: string;
  /** Đổi id agent/member trong câu thành tên hiển thị (Spec 054 §6). */
  humanize?: (text: string) => string;
  resolveReport?: ReportResolver;
}) {
  const { t } = useTranslation();
  const label = useNodeLabel();
  const [open, setOpen] = useState(false);
  const observations = report?.observations ?? [];
  const hypotheses = report?.hypotheses ?? [];
  const limitations = report?.limitations ?? [];
  const tree = buildSourceTree(sources as SourceRefExt[], hiddenIds);
  const hasReport = observations.length > 0 || hypotheses.length > 0 || limitations.length > 0;
  if (!tree.count && !tree.calculation && !hasReport) return null;
  const text = (value: string) => humanize(stripCitations(value));
  const heading = 'text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]';
  const shown = tree.nodes.slice(0, 2).map(label);
  const more = tree.count - shown.length;
  const chip = shown.length ? [shown.join(', '), more > 0 ? t('basedOn.more', { count: more }) : ''].filter(Boolean).join(' · ')
    : tree.calculation ? t('basedOn.calcShort') : t('details.toggle');
  return (
    <div role="group" aria-label={t('details.region')} className="w-full text-xs">
      <button type="button" data-testid="details-toggle" aria-expanded={open} onClick={() => setOpen((value) => !value)}
        className="inline-flex max-w-full items-center gap-1 rounded-md px-1 py-0.5 text-left text-[length:var(--chat-meta)] text-[var(--muted-foreground)] transition hover:bg-[var(--secondary)] hover:text-[var(--foreground)]">
        {(tree.nodes.length > 0 || tree.calculation) && <span className="flex-none">{t('basedOn.label')}</span>}
        <span className="min-w-0 truncate" data-testid="based-on">{chip}</span>
        <MorphIcon icon={ChevronDown} size={11} className={`flex-none transition-transform ${open ? '' : '-rotate-90'}`} />
      </button>
      {open && (
        <div data-testid="details-body" className="mt-2 space-y-3 border-l border-[var(--border)] pl-3 leading-5">
          {(tree.nodes.length > 0 || tree.calculation) && (
            <section aria-label={t('basedOn.region')}>
              <ul className="space-y-1" data-testid="source-tree">
                {tree.nodes.map((node) => (
                  <SourceRow key={node.ref.source_id} node={node} devUser={devUser} label={label}
                    resolveReport={resolveReport} />
                ))}
              </ul>
              {tree.calculation && <CalculationRow line={tree.calculation} devUser={devUser} />}
            </section>
          )}
          {observations.length > 0 && (
            <section aria-label={t('details.observations')}>
              <p className={heading}>{t('details.observations')}</p>
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[var(--foreground)]">
                {observations.map((item, index) => (
                  <li key={`o-${index}`}>
                    {text(item.statement)}
                    {item.claim_type === 'metric' && (
                      <span className="ml-1.5 rounded bg-[var(--secondary)] px-1 text-xs text-[var(--muted-foreground)]">
                        {t('details.metric')}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}
          {hypotheses.length > 0 && (
            <section aria-label={t('details.hypotheses')}>
              <p className={heading}>{t('details.hypotheses')}</p>
              <ul className="mt-1 list-disc space-y-1 pl-4 text-[var(--foreground)]">
                {hypotheses.map((item, index) => (
                  <li key={`h-${index}`}>
                    {text(item.statement)}
                    {item.basis && <div className="text-[var(--muted-foreground)]">{t('details.basis', { text: text(item.basis) })}</div>}
                    {item.needs_verification && (
                      <div className="text-[var(--muted-foreground)]">{t('details.verify', { text: text(item.needs_verification) })}</div>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}
          {limitations.length > 0 && (
            <section aria-label={t('details.limitations')}>
              <p className={heading}>{t('details.limitations')}</p>
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[var(--foreground)]">
                {limitations.map((item, index) => <li key={`l-${index}`}>{text(item)}</li>)}
              </ul>
            </section>
          )}
        </div>
      )}
    </div>
  );
}

/** Một nguồn của cây: tên (bấm xem nội dung đã dẫn, hoặc mở luồng với báo cáo của agent con), nguồn đầu vào bên dưới,
 * dòng "Cách tính" nếu nguồn này là kết quả tính. */
function SourceRow({ node, devUser, label, resolveReport, nested = false }: {
  node: SourceNode;
  devUser: string;
  label: (node: SourceNode) => string;
  resolveReport?: ReportResolver;
  nested?: boolean;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [technical, setTechnical] = useState(false);
  const report = node.kind === 'agent_report' ? resolveReport?.(node.ref) : undefined;
  const clock = report?.time ? formatClock(report.time) : '';
  const icon = node.kind === 'data' ? BarChart3 : FileText;
  const row = 'flex min-w-0 max-w-full items-center gap-1.5 rounded-md px-1 py-0.5 text-left text-[length:var(--chat-small)] text-[var(--foreground)] hover:bg-[var(--secondary)]';
  return (
    <li data-testid={nested ? 'source-child' : 'source-node'} data-kind={node.kind}>
      {node.kind === 'agent_report' ? (
        <button type="button" className={row} onClick={() => report?.onOpen?.()} disabled={!report?.onOpen}
          data-testid="source-report">
          {node.ref.agent_id && <AgentAvatarBox agentRef={node.ref.agent_id} size={18} />}
          <span className="min-w-0 truncate">{label(node)}</span>
          {clock && <span className="flex-none text-[var(--muted-foreground)]">· {clock}</span>}
          {report?.onOpen && <span className="flex-none font-semibold text-[var(--blue)]">{t('room.viewThread')}</span>}
        </button>
      ) : (
        <button type="button" className={row} aria-expanded={open} onClick={() => setOpen(!open)}>
          <MorphIcon icon={open ? ChevronDown : ChevronRight} size={12} className="flex-none text-[var(--muted-foreground)]" />
          <MorphIcon icon={icon} size={12} className="flex-none text-[var(--muted-foreground)]" />
          <span className="min-w-0 truncate">{label(node)}</span>
        </button>
      )}
      {open && (
        <div className="ml-5 mt-1 space-y-1">
          <SourceContent source={node.ref} devUser={devUser} note={node.tool ? 'tool' : null} />
          <button type="button" aria-expanded={technical} onClick={() => setTechnical(!technical)}
            className="text-[length:var(--chat-meta)] text-[var(--muted-foreground)] hover:underline">
            {t('basedOn.technical')}
          </button>
          {technical && (
            <p data-testid="source-technical" className="break-all font-mono text-[length:var(--chat-meta)] text-[var(--muted-foreground)]">
              {node.ref.provider} · {node.ref.source_id} · {node.ref.source_version}
            </p>
          )}
        </div>
      )}
      {(node.children.length > 0 || node.calculation) && (
        <ul className="ml-5 mt-0.5 space-y-0.5 border-l border-[var(--border)] pl-2">
          {node.children.map((child) => (
            <SourceRow key={child.ref.source_id} node={child} devUser={devUser} label={label} resolveReport={resolveReport} nested />
          ))}
          {node.calculation && <li><CalculationRow line={node.calculation} devUser={devUser} /></li>}
        </ul>
      )}
    </li>
  );
}

/** "Cách tính: N phép tính trên <đầu vào> ›" — mở ra là code + output của từng lần chạy (nguồn sandbox đã audit). */
function CalculationRow({ line, devUser }: { line: CalculationLine; devUser: string }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const count = line.calculations.length;
  const text = line.inputs.length ? t('basedOn.calc', { count, inputs: line.inputs.join(', ') }) : t('basedOn.calcNoInputs', { count });
  return (
    <div data-testid="source-calc">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}
        className="flex min-w-0 max-w-full items-center gap-1.5 rounded-md px-1 py-0.5 text-left text-[length:var(--chat-small)] text-[var(--muted-foreground)] hover:bg-[var(--secondary)]">
        <MorphIcon icon={Calculator} size={12} className="flex-none" />
        <span className="min-w-0 truncate">{text}</span>
        <MorphIcon icon={ChevronDown} size={11} className={`flex-none transition-transform ${open ? '' : '-rotate-90'}`} />
      </button>
      {open && (
        <div className="ml-5 mt-1 space-y-2">
          {line.calculations.map((calculation) => (
            <SourceContent key={calculation.source_id} source={calculation} devUser={devUser} note="sandbox" />
          ))}
        </div>
      )}
    </div>
  );
}
