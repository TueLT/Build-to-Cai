import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { createRoutineWebhook, deleteRoutineWebhook, type RoutineView, type RoutineWebhookSecret } from '../../api/client';
import { toastApiError, toastSuccess } from '../common/Toaster';
import { formatDateTime } from '../../lib/locale';
import { curlExample, webhookUrl } from './routineSchedule';

function CopyField({ label, value, multiline = false }: { label: string; value: string; multiline?: boolean }) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(value); setCopied(true); window.setTimeout(() => setCopied(false), 1500); } catch { /* chép tay từ ô */ }
  };
  return <div className="space-y-1">
    <div className="flex items-center justify-between gap-2">
      <span className="font-medium">{label}</span>
      <button type="button" className="btn ghost text-xs" onClick={() => void copy()} aria-label={t('routinePanel.webhook.copyLabel', { name: label })}>
        {copied ? t('routinePanel.webhook.copied') : t('routinePanel.webhook.copy')}
      </button>
    </div>
    {multiline
      ? <pre className="mono text-2xs whitespace-pre-wrap break-all rounded border border-[var(--border)] p-2">{value}</pre>
      : <code className="mono text-2xs block break-all rounded border border-[var(--border)] p-2">{value}</code>}
  </div>;
}

/** Spec 165 §3: webhook của một routine — bật, đổi khóa, tắt; khóa chỉ hiện một lần ngay sau khi tạo. */
export function RoutineWebhook({ routine, devUser, onChanged }: { routine: RoutineView; devUser: string; onChanged: () => void }) {
  const { t, i18n } = useTranslation();
  const [secret, setSecret] = useState<RoutineWebhookSecret | null>(null);
  const [busy, setBusy] = useState(false);
  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    try { await action(); onChanged(); } catch (cause) { toastApiError(cause); } finally { setBusy(false); }
  }
  const create = () => run(async () => {
    setSecret(await createRoutineWebhook(routine.routine_id, { devUser }));
    toastSuccess(t(routine.webhook ? 'routinePanel.webhook.rotated' : 'routinePanel.webhook.created'));
  });
  const [confirming, setConfirming] = useState(false);
  const revoke = () => run(async () => {
    await deleteRoutineWebhook(routine.routine_id, { devUser });
    setSecret(null); setConfirming(false);
    toastSuccess(t('routinePanel.webhook.revoked'));
  });
  const url = secret ? webhookUrl(secret.path) : null;
  return <section className="space-y-2 rounded border border-[var(--border)] p-2" aria-label={t('routinePanel.webhook.title')}>
    <div className="flex items-center justify-between gap-2">
      <h4 className="font-semibold">{t('routinePanel.webhook.title')}</h4>
      {routine.webhook && <span className="badge green">{t('routinePanel.webhook.on')}</span>}
    </div>
    <p className="text-[var(--muted-foreground)]">{t('routinePanel.webhook.intro')}</p>
    {routine.webhook && !secret && <p>{t('routinePanel.webhook.keyHint', { hint: routine.webhook.key_hint, time: formatDateTime(routine.webhook.created_at, i18n.language) })}</p>}
    {secret && url && <div className="space-y-2" role="status">
      <p className="font-medium">{t('routinePanel.webhook.showOnce')}</p>
      <CopyField label={t('routinePanel.webhook.url')} value={url} />
      <CopyField label={t('routinePanel.webhook.key')} value={secret.key} />
      <CopyField label={t('routinePanel.webhook.example')} value={curlExample(url, secret.key)} multiline />
      <p className="text-[var(--muted-foreground)]">{t('routinePanel.webhook.payloadHint')}</p>
    </div>}
    {confirming ? <div className="space-y-2" role="group" aria-label={t('routinePanel.webhook.revoke')}>
      <p>{t('routinePanel.webhook.confirmRevoke')}</p>
      <div className="flex gap-2 flex-wrap">
        <button type="button" className="btn danger text-xs" disabled={busy} onClick={() => void revoke()}>{t('routinePanel.webhook.revoke')}</button>
        <button type="button" className="btn ghost text-xs" disabled={busy} onClick={() => setConfirming(false)}>{t('routinePanel.cancel')}</button>
      </div>
    </div> : <div className="flex gap-2 flex-wrap">
      <button type="button" className="btn ghost text-xs" disabled={busy} onClick={() => void create()}>
        {t(routine.webhook ? 'routinePanel.webhook.rotate' : 'routinePanel.webhook.enable')}
      </button>
      {routine.webhook && <button type="button" className="btn ghost text-xs" disabled={busy} onClick={() => setConfirming(true)}>{t('routinePanel.webhook.revoke')}</button>}
    </div>}
  </section>;
}
