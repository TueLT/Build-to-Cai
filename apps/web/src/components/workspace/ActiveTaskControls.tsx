import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Navigation } from 'lucide';
import type { RunView } from '../../api/client';
import { MorphIcon } from '../common/MorphIcon';
import { AgentRefAvatar } from './AgentAvatar';
import { useRefDescription, useRefDisplay } from './identityDisplay';
import { SteerComposer } from './SteerComposer';
import { isHumanWait } from './ProviderStatus';
import { StopButton } from './StopButton';
import type { SteerTarget } from './steerTargets';

/** Spec 055 §4: nút "Điều hướng" (mở khung soạn chỉ dẫn) và "Dừng" cho một việc đang chạy của viewer. Gắn ở dòng việc /
 * khung việc của agent (`bare`: chỉ các nút — dòng việc đã nói agent và trạng thái) hoặc trong danh sách
 * `ActiveTaskControls`. */
export function TaskControls({ target, disabled = false, bare = false, canSteer = true, onSteer, onStop }: {
  target: SteerTarget;
  disabled?: boolean;
  bare?: boolean;
  /** false: run đang chờ người trả lời — chỉ dẫn mới không đến được agent, nên ẩn Điều hướng (vẫn còn Dừng). */
  canSteer?: boolean;
  onSteer: (target: SteerTarget, text: string) => void;
  onStop: (run: RunView) => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const describe = useRefDescription();
  const [steering, setSteering] = useState(false);
  const { run } = target;
  const steerable = canSteer && !isHumanWait(run);
  const name = refDisplay(run.agent_ref).label;
  const state = run.status === 'waiting_children' ? t('steer.waitingChildren')
    : run.status === 'waiting_human' ? t('steer.waiting') : t('steer.running');
  return (
    <div data-testid="task-controls" data-run-id={run.run_id} className="flex flex-col gap-1.5"
      style={bare ? undefined : { paddingLeft: `${Math.min(target.depth, 3) * 16}px` }}>
      <div className="flex flex-wrap items-center gap-2 text-xs">
        {!bare && (
          <>
            <AgentRefAvatar agentRef={run.agent_ref} size={16} />
            <span className="font-medium text-[var(--foreground)]" title={describe(run.agent_ref) || name}>{name}</span>
            <span className="text-[var(--muted-foreground)]">· {state}</span>
          </>
        )}
        <span className={`flex items-center gap-1 ${bare ? '' : 'ml-auto'}`}>
          {steerable && !run.stop_requested && (
            <button type="button" className="btn ghost !h-7 gap-1 text-xs" aria-expanded={steering}
              disabled={disabled} title={t('steer.actionHint')} onClick={() => setSteering((value) => !value)}>
              <MorphIcon icon={Navigation} size={11} />
              {t('steer.action')}
            </button>
          )}
          <StopButton run={run} agentName={name} disabled={disabled} onStop={onStop} />
        </span>
      </div>
      {steerable && steering && !run.stop_requested && (
        <SteerComposer agentName={name} disabled={disabled}
          onSubmit={(text) => { onSteer(target, text); setSteering(false); }}
          onCancel={() => setSteering(false)} />
      )}
    </div>
  );
}

/** Danh sách việc đang chạy của viewer kèm Điều hướng/Dừng, cạnh khung soạn; ẩn khi không có. Việc agent giao đã có
 * `TaskControls` trên dòng việc/khung việc (Spec 055 §3) nên danh sách chỉ còn việc không có dòng việc (run gốc). */
export function ActiveTaskControls({ targets, disabled = false, onSteer, onStop }: {
  targets: SteerTarget[];
  disabled?: boolean;
  onSteer: (target: SteerTarget, text: string) => void;
  onStop: (run: RunView) => void;
}) {
  const { t } = useTranslation();
  if (!targets.length) return null;
  return (
    <section aria-label={t('steer.region')}
      className="flex w-full flex-col gap-2 rounded-xl border border-[var(--border)] bg-[var(--card)] px-3 py-2">
      {targets.map((target) => (
        <TaskControls key={target.run.run_id} target={target} disabled={disabled} onSteer={onSteer} onStop={onStop} />
      ))}
    </section>
  );
}
