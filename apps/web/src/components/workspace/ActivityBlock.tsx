import React, { useEffect, useRef, useState } from 'react';
import type { Message, RunView } from '../../api/client';
import { RUN_STATUS_LABEL, TERMINAL_RUN_STATUSES, WAIT_REASON_LABEL } from './apiLabels';
import { MessageSources } from './MessageSources';
import { MorphIcon } from '../common/MorphIcon';
import { AlertCircle, Check, ChevronDown, ChevronRight, ShieldCheck, X } from 'lucide';

/** Toàn bộ run con (mọi cấp) dưới run gốc, kèm độ sâu; chặn vòng lặp child_refs. */
export function descendantRuns(root: RunView, runs: Record<string, RunView>): { run: RunView; depth: number }[] {
  const result: { run: RunView; depth: number }[] = [];
  const walk = (run: RunView, depth: number, seen: Set<string>) => {
    for (const id of run.child_refs) {
      const child = runs[id];
      if (!child || seen.has(id)) continue;
      result.push({ run: child, depth });
      walk(child, depth + 1, new Set(seen).add(id));
    }
  };
  walk(root, 0, new Set([root.run_id]));
  return result;
}

const WORD_LABEL: Record<string, string> = { kb: 'KB', sharepoint: 'SharePoint', hr: 'HR', gsm: 'GSM' };

/** Tên dễ đọc từ agent_ref ("agent-kb-specialist" → "KB specialist"); tooltip vẫn giữ ref gốc. */
export function agentName(ref: string): string {
  const words = ref.replace(/^agent-/, '').split('-').filter(Boolean).map((word) => WORD_LABEL[word] ?? word);
  const text = words.join(' ');
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : ref;
}

type Tone = 'working' | 'done' | 'waiting' | 'failed' | 'idle';

function toneOf(run: RunView): Tone {
  if (run.status === 'succeeded') return 'done';
  if (run.status === 'failed' || run.status === 'cancelled') return 'failed';
  if (run.status === 'waiting_human') return 'waiting';
  if (run.status === 'running' || run.status === 'waiting_children') return 'working';
  return 'idle';
}

function StatusIcon({ tone, size = 'sm' }: { tone: Tone; size?: 'sm' | 'md' }) {
  const box = size === 'md' ? 'h-4 w-4' : 'h-3.5 w-3.5';
  if (tone === 'working') {
    return <span aria-hidden="true" className={`${box} block flex-none animate-spin rounded-full border-2 border-[var(--blue)] border-t-transparent`} />;
  }
  if (tone === 'done') {
    return (
      <span aria-hidden="true" className={`${box} flex flex-none items-center justify-center rounded-full bg-[var(--blue)] text-white`}>
        <MorphIcon icon={Check} size={size === 'md' ? 10 : 9} />
      </span>
    );
  }
  if (tone === 'waiting') return <MorphIcon icon={AlertCircle} size={size === 'md' ? 16 : 14} className="flex-none text-[var(--amber)]" />;
  if (tone === 'failed') {
    return (
      <span aria-hidden="true" className={`${box} flex flex-none items-center justify-center rounded-full bg-[var(--red)] text-white`}>
        <MorphIcon icon={X} size={9} />
      </span>
    );
  }
  return <span aria-hidden="true" className={`${box} block flex-none rounded-full border border-[var(--border)]`} />;
}

/**
 * Khối "hoạt động" của một yêu cầu: tiêu đề tóm tắt trạng thái run gốc, bên trong là từng run con
 * với một dòng tóm tắt; bấm dòng để xem đầy đủ kết quả + nguồn. Kết quả agent con chỉ nằm ở đây,
 * không thành tin nhắn riêng. Khối tự thu gọn khi run gốc kết thúc; người dùng vẫn mở lại được.
 */
export function ActivityBlock({ rootRun, runs, messageByRunId, devUser, onOpenApproval }: {
  rootRun: RunView;
  runs: Record<string, RunView>;
  messageByRunId: Map<string, Message>;
  devUser: string;
  onOpenApproval: (proposalId: string) => void;
}) {
  const children = descendantRuns(rootRun, runs);
  const total = children.length;
  const done = children.filter(({ run }) => run.status === 'succeeded').length;
  const terminal = TERMINAL_RUN_STATUSES.includes(rootRun.status);
  const tree = [rootRun, ...children.map(({ run }) => run)];
  const humanWait = tree.find((run) => run.status === 'waiting_human');
  const approvalRun = tree.find((run) => run.status === 'waiting_human' && run.wait_reason === 'approval' && run.proposal_id);

  const [expanded, setExpanded] = useState(!terminal);
  const [openRows, setOpenRows] = useState<Set<string>>(new Set());
  const wasTerminal = useRef(terminal);
  useEffect(() => {
    // Chỉ tự đóng/mở khi run gốc đổi trạng thái kết thúc; sau đó để người dùng tự quyết.
    if (terminal !== wasTerminal.current) setExpanded(!terminal);
    wasTerminal.current = terminal;
  }, [terminal]);

  const name = agentName(rootRun.agent_ref);
  const progress = total ? ` · ${done}/${total} xong` : '';
  const headerTone: Tone = humanWait ? 'waiting' : toneOf(rootRun);
  const title =
    rootRun.status === 'queued' ? `${name} đang nhận yêu cầu…`
      : rootRun.status === 'succeeded' ? (total ? `Đã điều phối ${total} agent` : `${name} đã xử lý xong`)
      : rootRun.status === 'failed' ? `Công việc thất bại${progress}`
      : rootRun.status === 'cancelled' ? `Đã hủy${progress}`
      : humanWait?.wait_reason === 'approval' ? `Chờ bạn duyệt đề xuất${progress}`
      : humanWait?.wait_reason === 'input' ? `${agentName(humanWait.agent_ref)} cần thêm thông tin${progress}`
      : humanWait?.wait_reason === 'access' ? `${agentName(humanWait.agent_ref)} đang chờ cấp quyền${progress}`
      : total ? `${name} đang điều phối ${total} agent${progress}`
      : `${name} đang xử lý…`;

  const toggleRow = (runId: string) => setOpenRows((current) => {
    const next = new Set(current);
    if (next.has(runId)) next.delete(runId); else next.add(runId);
    return next;
  });

  const headerText = (
    <>
      <StatusIcon tone={headerTone} size="md" />
      <span className={`min-w-0 truncate ${headerTone === 'waiting' ? 'font-medium text-[var(--foreground)]' : ''}`}>{title}</span>
    </>
  );

  return (
    <section aria-label={`Hoạt động của ${name}`} className="text-[13px]">
      <div className="flex items-center gap-2">
        {total ? (
          <button
            type="button"
            aria-expanded={expanded}
            onClick={() => setExpanded((value) => !value)}
            className="group flex min-w-0 items-center gap-2 rounded-md py-0.5 text-left text-[var(--muted-foreground)] transition hover:text-[var(--foreground)]"
          >
            {headerText}
            <MorphIcon
              icon={ChevronDown}
              size={14}
              className={`flex-none opacity-60 transition-transform group-hover:opacity-100 ${expanded ? '' : '-rotate-90'}`}
            />
          </button>
        ) : (
          <div className="flex min-w-0 items-center gap-2 py-0.5 text-[var(--muted-foreground)]">{headerText}</div>
        )}
        {approvalRun && (
          <button
            type="button"
            onClick={() => onOpenApproval(approvalRun.proposal_id!)}
            className="btn primary !h-7 flex-none !px-2.5 text-xs inline-flex items-center gap-1"
          >
            <MorphIcon icon={ShieldCheck} size={12} /> Mở phiếu duyệt
          </button>
        )}
      </div>

      {total > 0 && (
        <div className={`grid transition-[grid-template-rows] duration-200 ease-out ${expanded ? 'grid-rows-[1fr]' : 'grid-rows-[0fr]'}`} inert={!expanded}>
          <div className="min-h-0 overflow-hidden">
            <ul className="ml-[7px] mt-1.5 space-y-0.5 border-l border-[var(--border)] pl-4">
              {children.map(({ run, depth }) => {
                const tone = toneOf(run);
                const message = messageByRunId.get(run.run_id);
                const detail = run.status === 'succeeded' ? message?.text ?? null : null;
                const summary = detail
                  ?? (run.status === 'waiting_human' && run.wait_reason ? WAIT_REASON_LABEL[run.wait_reason] : RUN_STATUS_LABEL[run.status]);
                const open = openRows.has(run.run_id);
                const rowContent = (
                  <>
                    <span className="mt-[3px] flex flex-none"><StatusIcon tone={tone} /></span>
                    <span className="min-w-0 flex-1">
                      <span className="flex items-baseline gap-2">
                        <span className="flex-none font-medium text-[var(--foreground)]" title={run.agent_ref}>{agentName(run.agent_ref)}</span>
                        {!open && (
                          <span className={`truncate text-xs ${tone === 'waiting' ? 'text-[var(--amber)]' : tone === 'failed' ? 'text-[var(--red)]' : 'text-[var(--muted-foreground)]'}`}>
                            {summary}
                          </span>
                        )}
                      </span>
                    </span>
                  </>
                );
                return (
                  <li key={run.run_id} style={{ paddingLeft: depth * 16 }}>
                    {detail ? (
                      <button
                        type="button"
                        aria-expanded={open}
                        onClick={() => toggleRow(run.run_id)}
                        className="group flex w-full items-start gap-2 rounded-md px-1.5 py-1 text-left hover:bg-[var(--secondary)]"
                      >
                        {rowContent}
                        <MorphIcon
                          icon={ChevronRight}
                          size={13}
                          className={`mt-[3px] flex-none text-[var(--muted-foreground)] transition-transform ${open ? 'rotate-90' : ''}`}
                        />
                      </button>
                    ) : (
                      <div className="flex items-start gap-2 px-1.5 py-1">{rowContent}</div>
                    )}
                    {open && detail && (
                      <div className="mb-1.5 ml-[30px] mr-1.5 space-y-2 text-xs leading-5 text-[var(--muted-foreground)]">
                        <p className="whitespace-pre-wrap break-words">{detail}</p>
                        {message && <MessageSources sources={message.source_refs} devUser={devUser} />}
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          </div>
        </div>
      )}
    </section>
  );
}
