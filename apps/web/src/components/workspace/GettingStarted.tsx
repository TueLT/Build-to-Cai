import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, Check, X } from 'lucide';
import { listMyConnectors, type ConversationView, type TaskView } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { useApprovalMode } from '../../api/useApprovalMode';
import { runnableAgents, useDirectory } from '../../api/useDirectory';
import { agentMascotColor } from '../../lib/agentMascotColor';
import { CaiMascot } from '../common/CaiMascot';
import { MorphIcon } from '../common/MorphIcon';
import { agentSuggestions } from './agentStarters';

/** Số agent hiện trong "Gặp đội của bạn"; còn lại gom thành một dòng. */
const TEAM_LIMIT = 4;

const hiddenKey = (devUser: string) => `cai.gettingStarted.hidden.${devUser}`;

function readHidden(devUser: string): boolean {
  try { return window.localStorage.getItem(hiddenKey(devUser)) === '1'; } catch { return false; }
}

function rememberHidden(devUser: string): void {
  try { window.localStorage.setItem(hiddenKey(devUser), '1'); } catch { /* chỉ là tiện ích hiển thị */ }
}

type StepId = 'assign' | 'connect' | 'approval' | 'result';

interface GettingStartedProps {
  devUser: string;
  conversations: ConversationView[];
  tasks: TaskView[];
  onStartWithAgent: (agentId: string) => void;
}

/**
 * Thẻ "Bắt đầu" đầu Trang chính cho người mới (Spec 140 §1, D3, D19; ON-2, ON-3, ON-5): bên trái "Gặp đội của bạn" (agent
 * người dùng chạy được, mỗi agent một nút mở hội thoại trống, nơi agent tự giới thiệu và gợi ý việc đầu tiên), bên phải
 * các bước tính từ dữ liệu thật — đã giao việc, đã kết nối tài khoản (chỉ khi danh mục có connector cá nhân), đã lưu chế độ
 * duyệt, đã có việc hoàn tất. Không tour tooltip. "Ẩn" nhớ theo người trên trình duyệt; xong mọi bước thì tự ẩn.
 */
export function GettingStarted(props: GettingStartedProps) {
  return <GettingStartedCard {...props} data={useGettingStartedData(props.devUser)} />;
}

/**
 * Dữ liệu thẻ cần ngoài hội thoại/việc: danh bạ, preference, connector cá nhân. `ready` = đã biết thẻ có hiện hay không;
 * Trang chính chờ `ready` (và hội thoại, việc của lần đọc đầu) rồi mới vẽ thẻ cùng lưới widget, để thẻ không hiện muộn rồi
 * đẩy lưới xuống (CLS, Spec 140 D16).
 */
export function useGettingStartedData(devUser: string) {
  const { agents, agentsLoading } = useDirectory();
  const prefs = useApprovalMode();
  const connectors = useApiResource((signal) => listMyConnectors({ devUser, signal }), [devUser], undefined,
    `my-connectors:${devUser}`);
  return {
    ready: !agentsLoading && prefs.loaded && !connectors.loading,
    agents, approvalVersion: prefs.version, connectors: connectors.data?.items ?? [],
  };
}

export function GettingStartedCard({ devUser, conversations, tasks, onStartWithAgent, data }: GettingStartedProps & {
  data: ReturnType<typeof useGettingStartedData>;
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { agents } = data;
  const [hidden, setHidden] = useState(() => readHidden(devUser));

  // Agent có gợi ý mở đầu (starters, rồi skill) lên trước: "Giao việc" mở agent đầu danh sách, nên người mới gặp ngay gợi ý.
  const team = runnableAgents(agents)
    .map((agent, index) => ({ agent, index, rank: agent.starters?.length ? 0 : agentSuggestions(agent).length ? 1 : 2 }))
    .sort((a, b) => a.rank - b.rank || a.index - b.index)
    .map(({ agent }) => agent);
  const personal = data.connectors.filter((item) => item.enabled);
  const steps: { id: StepId; done: boolean; go: () => void }[] = [
    { id: 'assign', done: conversations.length > 0, go: () => team[0] && onStartWithAgent(team[0].agent_id) },
    ...(personal.length ? [{ id: 'connect' as const, done: personal.some((item) => item.account.status === 'connected'),
      go: () => navigate('/settings/connectors') }] : []),
    { id: 'approval', done: data.approvalVersion > 0, go: () => navigate('/settings/approval') },
    { id: 'result', done: tasks.some((task) => task.status === 'completed'), go: () => navigate('/tasks') },
  ];
  const doneCount = steps.filter((step) => step.done).length;
  // Chưa biết đủ dữ liệu thì chưa vẽ (tránh thẻ hiện rồi biến mất ngay khi mọi bước đã xong).
  if (hidden || !data.ready || team.length === 0 || doneCount === steps.length) return null;

  const hide = () => { rememberHidden(devUser); setHidden(true); };
  return (
    <section aria-labelledby="getting-started-title"
      className="rounded-xl border border-[var(--border)] bg-[var(--background)] p-4 sm:p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 id="getting-started-title" className="text-sm font-semibold">{t('gettingStarted.title')}</h2>
          <p className="mt-0.5 text-xs text-[var(--muted-foreground)]">
            {t('gettingStarted.progress', { done: doneCount, total: steps.length })}
          </p>
        </div>
        <button type="button" className="icon-button -mr-1 -mt-1 flex-none" onClick={hide}
          aria-label={t('gettingStarted.hide')} title={t('gettingStarted.hide')}>
          <MorphIcon icon={X} size={15} />
        </button>
      </div>

      <div className="mt-4 grid gap-5 md:grid-cols-2">
        <div className="min-w-0">
          <h3 className="text-xs font-medium text-[var(--muted-foreground)]">{t('gettingStarted.teamTitle')}</h3>
          <ul className="mt-2 space-y-1.5">
            {team.slice(0, TEAM_LIMIT).map((agent) => (
              <li key={agent.agent_id} className="flex items-center gap-3 rounded-lg border border-[var(--border)] px-3 py-2">
                <CaiMascot color={agentMascotColor(agent.agent_id)} anim="idle" scale={4}
                  className="h-[25.2px] w-[36px] flex-none" />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium">{agent.name}</span>
                  {agent.description ? (
                    <span className="block truncate text-xs text-[var(--muted-foreground)]">{agent.description}</span>
                  ) : null}
                </span>
                <button type="button" className="btn small flex-none" onClick={() => onStartWithAgent(agent.agent_id)}
                  aria-label={t('gettingStarted.startWith', { name: agent.name })}>
                  {t('gettingStarted.start')}
                </button>
              </li>
            ))}
          </ul>
          {team.length > TEAM_LIMIT && (
            <p className="mt-1.5 text-xs text-[var(--muted-foreground)]">
              {t('gettingStarted.moreAgents', { count: team.length - TEAM_LIMIT })}
            </p>
          )}
        </div>

        <div className="min-w-0">
          <h3 className="text-xs font-medium text-[var(--muted-foreground)]">{t('gettingStarted.stepsTitle')}</h3>
          <ol className="mt-2 space-y-1.5">
            {steps.map((step) => (
              <li key={step.id} className="flex items-center gap-3 rounded-lg px-1 py-1.5">
                <span aria-hidden="true" className={`flex h-5 w-5 flex-none items-center justify-center rounded-full border ${
                  step.done ? 'border-[var(--green)] bg-[var(--green)] text-[var(--background)]' : 'border-[var(--border)]'}`}>
                  {step.done ? <MorphIcon icon={Check} size={12} /> : null}
                </span>
                <span className={`min-w-0 flex-1 text-sm ${step.done ? 'text-[var(--muted-foreground)] line-through' : ''}`}>
                  {t(`gettingStarted.steps.${step.id}`)}
                  <span className="sr-only">{step.done ? t('gettingStarted.doneSr') : t('gettingStarted.todoSr')}</span>
                </span>
                {!step.done && (
                  <button type="button" className="btn ghost small flex-none gap-1" onClick={step.go}>
                    {t(`gettingStarted.actions.${step.id}`)}<MorphIcon icon={ArrowRight} size={13} />
                  </button>
                )}
              </li>
            ))}
          </ol>
        </div>
      </div>
    </section>
  );
}
