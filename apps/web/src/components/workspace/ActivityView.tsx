import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router-dom';
import { useDirectory } from '../../api/useDirectory';
import { Dropdown } from '../common/Dropdown';
import { ActivityPanel } from './ActivityPanel';

const ALL = '';

/** Spec 166 (AC-1): trang Hoạt động — việc của mọi agent của người dùng; lọc một agent qua `?agent=` (deep link được). */
export function ActivityView({ devUser, onOpenConversation }: {
  devUser: string;
  onOpenConversation: (conversationId: string) => void;
}) {
  const { t } = useTranslation();
  const { agents } = useDirectory();
  const [params, setParams] = useSearchParams();
  const agentId = params.get('agent') ?? ALL;
  const options = [{ value: ALL, label: t('activityView.allAgents') },
    ...(agentId && !agents.some(agent => agent.agent_id === agentId) ? [{ value: agentId, label: agentId }] : []),
    ...agents.map(agent => ({ value: agent.agent_id, label: agent.name }))];
  return <div className="mx-auto max-w-3xl space-y-6">
    <header className="space-y-1">
      <h1 className="text-lg font-semibold">{t('activityView.title')}</h1>
      <p className="text-sm text-[var(--muted-foreground)]">{t('activityView.intro')}</p>
    </header>
    <div className="max-w-xs space-y-1 text-xs">
      <span className="block">{t('activityView.agentFilter')}</span>
      <Dropdown width="full" showCheckmark aria-label={t('activityView.agentFilter')} value={agentId} options={options}
        onChange={value => setParams(value ? { agent: value } : {}, { replace: true })} />
    </div>
    <ActivityPanel devUser={devUser} agentId={agentId || undefined} onOpenConversation={onOpenConversation} />
  </div>;
}
