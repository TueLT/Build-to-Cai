import { useTranslation } from 'react-i18next';
import { Check } from 'lucide';
import { MorphIcon } from './MorphIcon';

/**
 * Stepper ngang: mọi trạng thái suy ra từ một chỉ số `activeStep` (zero-based), theo cùng quy ước
 * `activeStep` của Material UI / `current` của Ant Design:
 *   index < activeStep → completed (dấu check), index === activeStep → current, còn lại → upcoming (mờ).
 * `activeStep >= steps.length` nghĩa là mọi bước đã xong.
 */
export type StepState = 'completed' | 'current' | 'upcoming';

export interface StepItem {
  key: string;
  label: string;
  description?: string | null;
}

export function stepState(index: number, activeStep: number): StepState {
  if (index < activeStep) return 'completed';
  if (index === activeStep) return 'current';
  return 'upcoming';
}

// Nhãn trạng thái bước cho screen reader/tooltip: i18n `steps.completed|current|upcoming`.

/** Vòng tròn đánh số (tương ứng StepIcon); bước đã xong thay số bằng dấu check. */
function Indicator({ index, state }: { index: number; state: StepState }) {
  return (
    <span
      aria-hidden="true"
      className={`relative z-[1] flex h-[17px] w-[17px] flex-none items-center justify-center rounded-full text-[8px] font-semibold ${
        state === 'completed'
          ? 'bg-[var(--selected)] text-[var(--background)]'
          : state === 'current'
            ? 'bg-[var(--selected)] text-[var(--background)] ring-[3px] ring-[var(--selected-soft)]'
            : 'border border-[var(--border)] bg-[var(--card)] text-[var(--muted-foreground)]'
      }`}
    >
      {state === 'completed' ? <MorphIcon icon={Check} size={9} /> : index + 1}
    </span>
  );
}

/** Đường nối ngang tới bước kế tiếp (tương ứng StepConnector), chạy giữa tâm hai vòng tròn;
    tô màu khi bước bên trái đã xong. */
function Separator({ completed }: { completed: boolean }) {
  return (
    <span
      aria-hidden="true"
      className={`absolute left-[calc(50%+12px)] right-[calc(-50%+12px)] top-2 h-0.5 rounded-full ${
        completed ? 'bg-[var(--selected)]' : 'bg-[var(--border)]'
      }`}
    />
  );
}

/** `hideLabels`: chỉ hiện vòng tròn + đường nối; tên/mô tả vẫn có trong tooltip và cho screen reader. */
function StepsRoot({ steps, activeStep, ariaLabel, hideLabels = false }: {
  steps: StepItem[];
  activeStep: number;
  ariaLabel: string;
  hideLabels?: boolean;
}) {
  const { t } = useTranslation();
  return (
    <ol aria-label={ariaLabel} className="flex items-start">
      {steps.map((step, index) => {
        const state = stepState(index, activeStep);
        const last = index === steps.length - 1;
        return (
          <li
            key={step.key}
            aria-current={state === 'current' ? 'step' : undefined}
            data-state={state}
            title={step.description ? `${step.label}\n${step.description}` : step.label}
            className="relative flex min-w-0 flex-1 flex-col items-center px-0.5 text-center"
          >
            <Indicator index={index} state={state} />
            {!last && <Separator completed={state === 'completed'} />}
            {hideLabels ? (
              <span className="sr-only">
                {step.label}{step.description ? `: ${step.description}` : ''} — {t(`steps.${state}`)}
              </span>
            ) : (<>
            <div
              className={`mt-1.5 line-clamp-2 w-full break-words text-xs leading-4 ${
                state === 'upcoming'
                  ? 'text-[var(--muted-foreground)]'
                  : state === 'current'
                    ? 'font-semibold text-[var(--foreground)]'
                    : 'font-medium text-[var(--foreground)]'
              }`}
            >
              {step.label}
              <span className="sr-only"> — {t(`steps.${state}`)}</span>
            </div>
            {step.description && (
              <p
                className={`mt-0.5 line-clamp-2 w-full break-words text-xs leading-4 ${
                  state === 'current' ? 'text-[var(--selected)]' : 'text-[var(--muted-foreground)]'
                } ${state === 'upcoming' ? 'opacity-70' : ''}`}
              >
                {step.description}
              </p>
            )}
            </>)}
          </li>
        );
      })}
    </ol>
  );
}

export const Steps = Object.assign(StepsRoot, { Indicator, Separator });
