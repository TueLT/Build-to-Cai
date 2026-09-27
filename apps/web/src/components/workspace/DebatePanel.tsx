import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { getRunDebate, type DebateJudgmentCommand, type DebateView, type RunView } from '../../api/client';
import { useRefDisplay } from './identityDisplay';
import { MorphIcon } from '../common/MorphIcon';
import { ChevronDown, ChevronRight, Scale } from 'lucide';

type Summary = NonNullable<DebateView['summary']>;

function SummaryBlock({ summary }: { summary: Summary }) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  return (
    <div className="space-y-2 text-sm leading-6 text-[var(--foreground)]">
      <div className="text-[10px] font-bold uppercase tracking-wide text-[var(--blue)]">
        {summary.platform_generated ? t('debate.platformSummary') : t('debate.summary')}
      </div>
      {summary.agreed_points && summary.agreed_points.length > 0 && (
        <div>
          <div className="text-xs font-semibold">{t('debate.agreed')}</div>
          <ul className="list-disc pl-5">{summary.agreed_points.map((point) => <li key={point}>{point}</li>)}</ul>
        </div>
      )}
      {summary.disputed_points && summary.disputed_points.length > 0 && (
        <div>
          <div className="text-xs font-semibold">{t('debate.disputed')}</div>
          <ul className="list-disc pl-5">
            {summary.disputed_points.map((point, index) => (
              <li key={`${point.point}-${index}`}>
                {point.point}
                <ul className="list-[circle] pl-5 text-[var(--muted-foreground)]">
                  {(point.positions ?? []).map((position) => (
                    <li key={position.participant_id}>
                      <span className="font-medium text-[var(--foreground)]">{refDisplay(position.participant_id).label}</span>
                      {': '}{position.position}
                      {position.source_refs && position.source_refs.length > 0 && (
                        <span className="ml-1 text-[11px]">[{position.source_refs.join(', ')}]</span>
                      )}
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        </div>
      )}
      {summary.recommendation && (
        <div><span className="text-xs font-semibold">{t('debate.recommendation')}: </span>{summary.recommendation}</div>
      )}
      {summary.conclusion && (
        <div><span className="text-xs font-semibold">{t('debate.conclusion')}: </span>{summary.conclusion}</div>
      )}
      {summary.limitations && summary.limitations.length > 0 && (
        <div className="text-xs text-[var(--amber)]">
          <span className="font-semibold">{t('debate.limitations')}: </span>{summary.limitations.join(' ')}
        </div>
      )}
    </div>
  );
}

function Rounds({ debate }: { debate: DebateView }) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  return (
    <ol className="space-y-3" aria-label={t('debate.title')}>
      {debate.rounds.map((round) => (
        <li key={round.round} className="rounded-lg border border-[var(--border)] p-3">
          <h4 className="text-xs font-bold text-[var(--foreground)]">{t('debate.roundTitle', { round: round.round })}</h4>
          <ul className="mt-2 space-y-2">
            {round.arguments.map((argument) => (
              <li key={argument.participant_id} aria-label={`${refDisplay(argument.participant_id).label} — ${t('debate.roundTitle', { round: round.round })}`}>
                <div className="text-xs font-semibold text-[var(--foreground)]" title={argument.participant_id}>
                  {refDisplay(argument.participant_id).label}
                </div>
                <div className="whitespace-pre-wrap break-words text-sm leading-6 text-[var(--foreground)]">
                  {argument.withheld
                    ? t('debate.withheld')
                    : argument.status === 'failed'
                      ? t('debate.failed', { code: argument.failure_code ?? '—' })
                      : argument.argument}
                </div>
                {argument.citations.length > 0 && (
                  <div className="mt-1 text-[11px] text-[var(--muted-foreground)]">
                    {t('debate.citations')}: {argument.citations.map((citation) => `${citation.label} (${citation.source_id})`).join('; ')}
                  </div>
                )}
              </li>
            ))}
          </ul>
          {round.assessment && (
            <div className="mt-2 text-[11px] text-[var(--muted-foreground)]">
              {round.assessment.consensus ? t('debate.consensusYes') : t('debate.consensusNo')}
              {round.assessment.open_points && round.assessment.open_points.length > 0 &&
                ` · ${t('debate.openPoints', { points: round.assessment.open_points.join('; ') })}`}
            </div>
          )}
        </li>
      ))}
    </ol>
  );
}

/**
 * Tranh luận của một run (Spec 019, D5): tổng hợp của moderator hiện mặc định, "Xem tranh luận" mở rộng
 * theo vòng; khi chờ phân xử, requester chọn một bên, đưa kết luận khác hoặc thêm một vòng (chỉ khi chưa
 * chạm số vòng tối đa). Phân xử đi qua reply của đúng wait đang mở.
 */
export function DebatePanel({ run, devUser, busy = false, onJudge }: {
  run: RunView;
  devUser: string;
  busy?: boolean;
  onJudge: (run: RunView, text: string, judgment: DebateJudgmentCommand) => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const [debate, setDebate] = useState<DebateView | null>(null);
  const [error, setError] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [conclusion, setConclusion] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    getRunDebate(run.run_id, { devUser, signal: controller.signal })
      .then((view) => { setDebate(view); setError(false); })
      .catch((cause) => {
        if (controller.signal.aborted || (cause instanceof DOMException && cause.name === 'AbortError')) return;
        setError(true);
      });
    return () => controller.abort();
  }, [run.run_id, run.version, run.status, run.wait_revision, devUser]);

  if (error && !debate) {
    return <div role="alert" className="text-xs text-[var(--red)]">{t('debate.loadError')}</div>;
  }
  if (!debate) return null;
  const pending = debate.pending_judgment && debate.pending_judgment.can_judge ? debate.pending_judgment : null;
  const judgeRun = pending ? { ...run, wait_id: pending.wait_id, wait_revision: pending.wait_revision } : run;
  const judge = (text: string, judgment: DebateJudgmentCommand) => {
    if (!pending || busy) return;
    onJudge(judgeRun, text, judgment);
  };

  return (
    <section
      aria-label={t('debate.region', { question: debate.question })}
      className="rounded-xl border border-[var(--border)] bg-[var(--card)] p-4"
    >
      <header className="flex flex-wrap items-center gap-2">
        <MorphIcon icon={Scale} size={16} className="text-[var(--blue)]" />
        <h3 className="text-sm font-bold text-[var(--foreground)]">{t('debate.title')}</h3>
        <span className="rounded-full bg-[var(--secondary)] px-2 py-0.5 text-[11px]" data-testid="debate-status">
          {t(`debate.status.${debate.status}`)}
        </span>
        <span className="text-[11px] text-[var(--muted-foreground)]">
          {t('debate.rounds', { count: debate.rounds_completed, max: debate.max_rounds })}
        </span>
      </header>
      <p className="mt-2 text-sm font-medium text-[var(--foreground)]">{debate.question}</p>
      {debate.end_reason && (
        <p className="mt-1 text-[11px] text-[var(--muted-foreground)]">{t(`debate.endReason.${debate.end_reason}`)}</p>
      )}

      <div className="mt-3">
        {debate.summary ? (
          <SummaryBlock summary={debate.summary} />
        ) : debate.summary_withheld ? (
          <p className="text-xs text-[var(--muted-foreground)]">{t('debate.summaryWithheld')}</p>
        ) : (
          <p className="text-xs text-[var(--muted-foreground)]">{t('debate.inProgress', { round: debate.rounds_completed + 1 })}</p>
        )}
      </div>

      {debate.judgments && debate.judgments.length > 0 && (
        <div className="mt-3 text-xs text-[var(--foreground)]">
          <div className="font-semibold">{t('debate.judgments')}</div>
          <ul className="list-disc pl-5">
            {debate.judgments.map((item, index) => (
              <li key={index}>
                {item.choice === 'side'
                  ? t('debate.judgment.side', { name: refDisplay(item.participant_id ?? '').label })
                  : item.choice === 'more_round'
                    ? t('debate.judgment.more_round', { round: item.after_round })
                    : t('debate.judgment.conclusion', { text: item.text })}
              </li>
            ))}
          </ul>
        </div>
      )}

      {debate.rounds.length > 0 && (
        <div className="mt-3">
          <button
            type="button"
            className="flex items-center gap-1 text-xs font-medium text-[var(--blue)]"
            aria-expanded={expanded}
            onClick={() => setExpanded((value) => !value)}
          >
            <MorphIcon icon={expanded ? ChevronDown : ChevronRight} size={14} />
            {expanded ? t('debate.hide') : t('debate.show', { count: debate.rounds.length })}
          </button>
          {expanded && <div className="mt-2"><Rounds debate={debate} /></div>}
        </div>
      )}

      {pending && (
        <div role="group" aria-label={t('debate.judgeGroup')} className="mt-4 space-y-2 border-t border-[var(--border)] pt-3">
          <p className="text-[11px] text-[var(--muted-foreground)]">{t('debate.judgeHint')}</p>
          <div className="flex flex-wrap gap-2">
            {debate.participants.map((participant) => {
              const name = refDisplay(participant).label;
              return (
                <button key={participant} type="button" className="btn primary !h-7 text-xs" disabled={busy}
                  onClick={() => judge(t('debate.pickSideText', { name }), { choice: 'side', participant_id: participant })}>
                  {t('debate.pickSide', { name })}
                </button>
              );
            })}
            <button type="button" className="btn ghost !h-7 text-xs" disabled={busy || !pending.more_round_allowed}
              onClick={() => judge(t('debate.moreRoundText'), { choice: 'more_round' })}>
              {t('debate.moreRound')}
            </button>
          </div>
          {!pending.more_round_allowed && (
            <p className="text-[11px] text-[var(--muted-foreground)]">{t('debate.moreRoundUnavailable', { max: debate.max_rounds })}</p>
          )}
          <form
            className="flex items-end gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              const text = conclusion.trim();
              if (!text) return;
              judge(text, { choice: 'conclusion' });
              setConclusion('');
            }}
          >
            <label className="flex-1 text-xs">
              <span className="mb-1 block font-medium">{t('debate.otherConclusion')}</span>
              <textarea
                className="w-full rounded-lg border border-[var(--border)] bg-[var(--background)] p-2 text-sm"
                rows={2}
                value={conclusion}
                placeholder={t('debate.otherConclusionPlaceholder')}
                onChange={(event) => setConclusion(event.target.value)}
              />
            </label>
            <button type="submit" className="btn ghost !h-7 text-xs" disabled={busy || !conclusion.trim()}>
              {t('debate.submitConclusion')}
            </button>
          </form>
        </div>
      )}
    </section>
  );
}
