import { useTranslation } from 'react-i18next';
import { uiLocale } from '../../lib/locale';
import type { AgentConfigurationView, CreateConfigurationRevisionCommand } from '../../api/client';
import { Slider } from '../common/Slider';
import { fieldClass, sectionClass, sectionHeadingClass } from './AgentFormParts';

/** Thanh trượt cho tham số model của agent (Spec 058 §11): mức suy nghĩ và trần một lần chạy. */

type ReasoningEffort = NonNullable<CreateConfigurationRevisionCommand['reasoning_effort']>;
type AgentBudget = NonNullable<CreateConfigurationRevisionCommand['budget']>;
/** Thanh trượt chỉ có ba mức: `minimal` không còn là lựa chọn (backend vẫn nhận; giá trị `minimal` có sẵn hiện ở mức Thấp). */
export const REASONING_EFFORTS: ReasoningEffort[] = ['low', 'medium', 'high'];

/** Bước của thanh trượt token: trần lớn thì nhảy 10.000 để kéo ít chạm, trần nhỏ (dev/test) thì từng token. */
const tokenStep = (ceiling: number) => ceiling >= 200_000 ? 10_000 : ceiling >= 20_000 ? 1_000 : 1;

/** Trần riêng của agent theo dạng gọn: chỉ giữ trường có giá trị; không còn trường nào = null (dùng trần chung). */
export function budgetOf(budget: AgentBudget | null | undefined): AgentBudget | null {
  const next: AgentBudget = {};
  if (budget?.max_model_steps != null) next.max_model_steps = budget.max_model_steps;
  if (budget?.max_tokens != null) next.max_tokens = budget.max_tokens;
  return Object.keys(next).length ? next : null;
}

/** Mức suy nghĩ: bốn mức rời rạc trên một thanh; bật "Theo model" thì dùng mức của catalog (hoặc mặc định provider). */
export function ReasoningEffortField({ effort, modelDefault, onChange }: {
  effort: ReasoningEffort | null;
  /** Mức catalog khai cho model đang chọn; không có = mặc định của provider. */
  modelDefault: ReasoningEffort | undefined;
  onChange: (effort: ReasoningEffort | null) => void;
}) {
  const { t } = useTranslation();
  const label = (item: ReasoningEffort) => t(`agents.reasoningEfforts.${item}`);
  const shown = effort ?? modelDefault ?? 'medium';
  const inherited = effort === null;
  return <div className="space-y-2">
    <Slider label={t('agents.reasoningEffort')} value={Math.max(REASONING_EFFORTS.indexOf(shown), 0)} min={0} max={REASONING_EFFORTS.length - 1}
      disabled={inherited}
      format={index => inherited && !modelDefault ? t('agents.reasoningEffortProvider') : label(REASONING_EFFORTS[index])}
      marks={REASONING_EFFORTS.map((item, index) => ({ value: index, label: label(item) }))}
      onChange={index => onChange(REASONING_EFFORTS[index])} />
    <label className="flex items-center gap-2 text-xs font-normal">
      <input type="checkbox" className="accent-[var(--selected)]" checked={inherited}
        onChange={event => onChange(event.target.checked ? null : modelDefault ?? 'medium')} />
      {modelDefault ? t('agents.reasoningEffortDefault', { effort: label(modelDefault) }) : t('agents.reasoningEffortProvider')}
    </label>
  </div>;
}

function LimitSlider({ label, ceiling, fallback, value, min, step, unit, onChange }: {
  /** `ceiling`: trần platform (đầu thanh trượt); `fallback`: trần mặc định của agent khi không đặt riêng. */
  label: string; ceiling: number; fallback: number; value: number | undefined; min: number; step: number;
  unit: 'agents.limitSteps' | 'agents.limitTokens';
  onChange: (value: number | null) => void;
}) {
  const { t } = useTranslation();
  const custom = value !== undefined;
  const shown = Math.min(fallback, ceiling);
  const show = (amount: number) => t(unit, { count: amount, value: amount.toLocaleString(uiLocale()) });
  return <div className="space-y-2">
    <Slider label={label} value={Math.min(custom ? value : shown, ceiling)} min={Math.min(min, ceiling)} max={ceiling}
      step={step} disabled={!custom} format={amount => custom ? show(amount) : t('agents.limitShared', { value: show(shown) })}
      onChange={onChange} />
    <label className="flex items-center gap-2 text-xs font-normal">
      <input type="checkbox" className="accent-[var(--selected)]" checked={!custom}
        onChange={event => onChange(event.target.checked ? null : shown)} />
      {t('agents.limitUseShared', { value: show(shown) })}
    </label>
  </div>;
}

/** Trần số lượt gọi model và token của một lần chạy (Spec 170 §13): thay trần mặc định của agent (trần chung, hoặc trần máy
 * tính khi agent có tool máy tính), nâng hoặc hạ tới trần platform. */
export function RunLimitsSection({ budget, ceilings, onChange }: {
  budget: AgentBudget | null | undefined;
  ceilings: NonNullable<AgentConfigurationView['budget_ceilings']>;
  onChange: (budget: AgentBudget | null) => void;
}) {
  const { t } = useTranslation();
  const current = budgetOf(budget) ?? {};
  const change = (key: keyof AgentBudget) => (value: number | null) =>
    onChange(budgetOf({ ...current, [key]: value }));
  const step = tokenStep(ceilings.max_tokens);
  return <section className={sectionClass} aria-label={t('agents.sectionLimits')}>
    <h3 className={sectionHeadingClass}>{t('agents.sectionLimits')}</h3>
    <div className="grid gap-6 md:grid-cols-2">
      <div className={fieldClass}>
        <LimitSlider label={t('agents.maxModelSteps')} ceiling={ceilings.max_model_steps} fallback={ceilings.default_max_model_steps}
          value={current.max_model_steps ?? undefined} min={1} step={1} unit="agents.limitSteps" onChange={change('max_model_steps')} />
      </div>
      <div className={fieldClass}>
        <LimitSlider label={t('agents.maxTokens')} ceiling={ceilings.max_tokens} fallback={ceilings.default_max_tokens}
          value={current.max_tokens ?? undefined} min={step} step={step} unit="agents.limitTokens" onChange={change('max_tokens')} />
      </div>
    </div>
  </section>;
}
