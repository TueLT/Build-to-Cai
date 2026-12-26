import { useEffect, useId, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  ApiError, asApiError, grantMyConsent, listConnectorAccounts, listMyConsents, startMyAccountLink,
  type ConnectedAccountView, type ConnectionNeeded, type ConnectorConsentsView, type RunActivityItem,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { ConnectorTile } from './connectorLogo';
import { isOAuthReturnMessage, openConnectWindow } from './connectWindow';

/**
 * Thẻ "Cho phép" dưới câu trả lời (Spec 164 §3): agent cần dùng tài khoản riêng của người hỏi mà người đó chưa cho phép
 * → gateway không gọi server và dòng hoạt động có `connection_needed` với `reason: consent`. Mỗi (connector, agent) một
 * thẻ, chỉ người hỏi của lượt thấy (như thẻ Kết nối, Spec 137).
 *
 * - Chọn Chỉ lần này (mặc định; dùng cho lượt nhắn tới của bạn trong hội thoại này), Luôn cho phép <agent>, Luôn cho phép
 *   mọi agent. Chưa có tài khoản dùng được → **Kết nối và cho phép**: ghi đồng ý rồi mở cửa sổ đăng nhập.
 * - Xong → "Đã cho phép" kèm **Làm tiếp** (gửi agent một câu nhờ làm tiếp, không tự chạy lại). Bỏ qua → "Đã bỏ qua",
 *   không lưu consent và gửi agent một lượt mới yêu cầu tiếp tục mà không dùng tài khoản đó.
 * - Đã trả lời (đồng ý `always` cho agent hoặc mọi agent, hay đồng ý một lần trong hội thoại tạo sau lời gọi bị chặn) →
 *   không vẽ, kể cả sau khi tải lại trang.
 */

export interface ConsentNeed {
  need: ConnectionNeeded;
  /** Lúc lời gọi tool bị chặn: đồng ý một lần tạo sau mốc này là câu trả lời cho thẻ. */
  at: string;
}

/** Mỗi (connector, agent) một thẻ: lần cần gần nhất của lượt. */
export function consentNeeds(items: RunActivityItem[]): ConsentNeed[] {
  const needs = new Map<string, ConsentNeed>();
  for (const item of items) {
    const need = item.kind === 'tool_call' ? item.connection_needed : null;
    if (!need || need.reason !== 'consent') continue;
    const key = `${need.connector_id}:${need.agent_id ?? ''}`;
    needs.delete(key);
    needs.set(key, { need, at: item.started_at });
  }
  return [...needs.values()];
}

/** Thẻ đã được trả lời (ở thẻ này, thẻ khác hay Cài đặt). */
export function consentAnswered(data: ConnectorConsentsView | null | undefined, { need, at }: ConsentNeed): boolean {
  if (!data) return false;
  const standing = data.items.some((consent) => consent.connector_id === need.connector_id
    && (consent.agent_id == null || consent.agent_id === need.agent_id));
  const once = data.once.some((consent) => consent.connector_id === need.connector_id
    && consent.agent_id === need.agent_id && Date.parse(consent.created_at) >= Date.parse(at));
  return standing || once;
}

interface CardsProps {
  items: RunActivityItem[];
  devUser: string;
  requester?: string | null;
  conversationId?: string | null;
  onContinue?: (prompt: string) => void;
  navigateExternal?: (url: string) => void;
}

export function ConsentCards({ items, devUser, requester, conversationId, onContinue, navigateExternal }: CardsProps) {
  const needs = requester === devUser ? consentNeeds(items) : [];
  if (needs.length === 0 || !conversationId) return null;
  return <ConsentCardList needs={needs} devUser={devUser} conversationId={conversationId} onContinue={onContinue}
    navigateExternal={navigateExternal} />;
}

function ConsentCardList({ needs, devUser, conversationId, onContinue, navigateExternal }: {
  needs: ConsentNeed[]; devUser: string; conversationId: string; onContinue?: (prompt: string) => void;
  navigateExternal?: (url: string) => void;
}) {
  const consents = useApiResource((signal) => listMyConsents({ devUser, conversationId, signal }), [devUser, conversationId]);
  if (consents.loading && !consents.data) return null;
  return (
    <div className="mt-2 space-y-2" data-testid="consent-cards">
      {consents.error && <ApiErrorBanner error={consents.error} onRetry={consents.reload} />}
      {needs.map((item) => (
        <ConsentCard key={`${item.need.connector_id}:${item.need.agent_id ?? ''}`} item={item} devUser={devUser}
          conversationId={conversationId} answered={consentAnswered(consents.data, item)} onGranted={consents.reload}
          onContinue={onContinue} navigateExternal={navigateExternal} />
      ))}
    </div>
  );
}

type Choice = 'once' | 'agent' | 'all';
type Phase = 'idle' | 'saving' | 'waiting';

const usable = (account: ConnectedAccountView | undefined) =>
  !!account && account.status === 'connected' && account.health !== 'reauth_required' && account.health !== 'missing_scopes';

function ConsentCard({ item, devUser, conversationId, answered, onGranted, onContinue,
  navigateExternal = (url) => window.location.assign(url) }: {
  item: ConsentNeed;
  devUser: string;
  conversationId: string;
  answered: boolean;
  onGranted: () => void;
  onContinue?: (prompt: string) => void;
  navigateExternal?: (url: string) => void;
}) {
  const { t } = useTranslation();
  const { need } = item;
  const name = need.connector_name || need.connector_id;
  const agent = need.agent_name || need.agent_id || t('connections.consent.agentFallback');
  const accounts = useApiResource((signal) => listConnectorAccounts('my', need.connector_id, { devUser, signal }),
    [need.connector_id, devUser]);
  const [choice, setChoice] = useState<Choice>('once');
  const [phase, setPhase] = useState<Phase>('idle');
  const [granted, setGranted] = useState(false);
  const [skipped, setSkipped] = useState(false);
  const [continued, setContinued] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const popup = useRef<Window | null>(null);
  const reload = useRef(accounts.reload);
  reload.current = accounts.reload;
  const groupId = useId();

  const list = accounts.data?.accounts ?? [];
  // Không đọc được trạng thái tài khoản → coi như dùng được (lời gọi sau sẽ hiện thẻ Kết nối nếu cần).
  const ready = accounts.error ? true : usable(list.find((account) => account.default) ?? list[0]);

  useEffect(() => {
    if (phase !== 'waiting') return undefined;
    const onMessage = (event: MessageEvent) => {
      if (!isOAuthReturnMessage(event) || event.data.connector !== need.connector_id) return;
      if (event.data.result === 'denied') setNotice(t('connections.account.returnDenied'));
      else if (event.data.result !== 'connected') {
        setNotice(t('connections.account.returnError', { reason: event.data.reason ?? 'error' }));
      }
      setPhase('idle');
      reload.current();
    };
    const timer = window.setInterval(() => {
      if (popup.current && popup.current.closed) {
        popup.current = null;
        setPhase('idle');
        reload.current();
      }
    }, 600);
    window.addEventListener('message', onMessage);
    return () => { window.removeEventListener('message', onMessage); window.clearInterval(timer); };
  }, [phase, need.connector_id, t]);

  if (accounts.loading && !accounts.data) return null;
  if (answered && !granted && !skipped) return null;
  const done = granted && ready && phase === 'idle';

  const connect = async () => {
    const view = await startMyAccountLink(need.connector_id, { devUser });
    const opened = openConnectWindow(view.authorization_url);
    if (!opened) {
      navigateExternal(view.authorization_url);
      return;
    }
    popup.current = opened;
    setPhase('waiting');
  };

  const allow = async () => {
    setError(null);
    setNotice(null);
    setPhase('saving');
    try {
      if (!granted) {
        await grantMyConsent(need.connector_id, {
          agent_id: choice === 'all' ? null : need.agent_id ?? null,
          scope: choice === 'once' ? 'once' : 'always',
          conversation_id: choice === 'once' ? conversationId : null,
        }, { devUser });
        setGranted(true);
        onGranted();
      }
      if (!ready) await connect();
      else setPhase('idle');
    } catch (cause) {
      setError(asApiError(cause));
      setPhase('idle');
    }
  };

  const skip = () => {
    setSkipped(true);
    if (onContinue && !continued) {
      setContinued(true);
      onContinue(t('connections.consent.skipPrompt', { agent, name }));
    }
  };

  const title = done ? t('connections.consent.doneTitle', { agent, name })
    : skipped ? t('connections.consent.skippedTitle', { agent, name })
      : t('connections.consent.title', { agent, name });
  const action = granted ? t('connections.card.connect')
    : ready ? t('connections.consent.allow') : t('connections.consent.connectAndAllow');
  return (
    <section aria-label={title} data-testid="consent-card" data-connector={need.connector_id} data-agent={need.agent_id ?? ''}
      data-phase={done ? 'allowed' : skipped ? 'skipped' : phase}
      className="flex max-w-xl items-start gap-3 rounded-xl border border-[var(--border)] bg-[var(--card)] p-3">
      <ConnectorTile id={need.connector_id} name={name} />
      <div className="min-w-0 flex-1 space-y-2">
        <p className="text-sm font-medium">{title}</p>
        {done ? (
          <p className="text-xs text-[var(--muted-foreground)]">
            {t(choice === 'once' ? 'connections.consent.doneOnce' : choice === 'all' ? 'connections.consent.doneAll'
              : 'connections.consent.doneAgent', { agent, name })}
          </p>
        ) : skipped ? null : (
          <>
            <p className="text-xs text-[var(--muted-foreground)]">{t('connections.consent.body', { agent, name })}</p>
            {!granted && (
              <fieldset className="space-y-1" disabled={phase !== 'idle'}>
                <legend className="sr-only">{t('connections.consent.choiceLabel')}</legend>
                {(['once', 'agent', 'all'] as const).map((value) => (
                  <label key={value} className="flex items-center gap-2 text-xs">
                    <input type="radio" name={groupId} value={value} checked={choice === value}
                      onChange={() => setChoice(value)} />
                    <span>{t(`connections.consent.choice.${value}`, { agent })}</span>
                  </label>
                ))}
              </fieldset>
            )}
          </>
        )}
        {phase === 'waiting' && (
          <p role="status" className="text-xs text-[var(--muted-foreground)]">{t('connections.card.waiting')}</p>
        )}
        {notice && <p role="status" className="text-xs text-[var(--amber)]">{notice}</p>}
        {error && <ApiErrorBanner error={error} />}
        {!skipped && (
          <div className="flex flex-wrap gap-2">
            {done ? (
              onContinue && (
                <button type="button" className="btn small primary" disabled={continued}
                  onClick={() => { setContinued(true); onContinue(t('connections.consent.continuePrompt', { agent, name })); }}>
                  {t('connections.card.continue')}
                </button>
              )
            ) : (
              <>
                <button type="button" className="btn small primary" disabled={phase !== 'idle'} onClick={() => void allow()}>
                  {action}
                </button>
                {!granted && (
                  <button type="button" className="btn small ghost" disabled={phase !== 'idle'}
                    onClick={skip}>
                    {t('connections.consent.skip')}
                  </button>
                )}
              </>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
