import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  ApiError, asApiError, listProviderKeys, removeProviderKey, saveProviderKey, type ProviderKeyView, type ProviderKeysView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { formatDateTime } from '../../lib/locale';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { InlineAlert } from '../common/InlineAlert';
import { LoadingRegion } from '../common/Loading';
import { Modal } from '../common/Modal';
import { toastSuccess } from '../common/Toaster';
import { fieldClass, sectionClass, sectionHeadingClass } from '../workspace/AgentFormParts';

/** Mã lỗi của route khóa có câu riêng (i18n `settings.providers.errors.*`); mã khác dùng banner chung. */
const KEY_ERRORS = new Set([
  'provider_key_invalid', 'provider_key_unverified', 'provider_key_malformed', 'provider_key_rate_limited',
  'provider_keys_unavailable',
]);

export function useProviderKeysAccess(devUser: string): boolean | null {
  const probe = useApiResource((signal) => listProviderKeys({ devUser, signal }).then(() => true), [devUser]);
  if (probe.data === true) return true;
  return probe.loading ? null : false;
}

/**
 * Mục "Nhà cung cấp model" (Spec 121 §6): khóa API riêng của tổ chức cho OpenAI và Anthropic. Khóa được kiểm với nhà
 * cung cấp trước khi lưu, lưu mã hóa và không bao giờ hiện lại (chỉ 4 ký tự cuối); ô nhập xóa ngay sau khi gửi. Chưa
 * đặt khóa thì agent dùng khóa của nền tảng (nếu có); khóa bị từ chối lúc chạy thì thẻ báo lỗi và chờ khóa mới.
 */
export function ProviderKeySettings({ devUser }: { devUser: string }) {
  const { t } = useTranslation();
  const keys = useApiResource((signal) => listProviderKeys({ devUser, signal }), [devUser], undefined,
    `settings:provider-keys:${devUser}`);
  const [view, setView] = useState<ProviderKeysView | null>(null);
  const current = view ?? keys.data;
  if (!current) {
    return keys.error ? <ApiErrorBanner error={keys.error} onRetry={keys.reload} />
      : <LoadingRegion loading label={t('settings.loading')} />;
  }
  return (
    <div className="max-w-2xl space-y-8">
      <section className={sectionClass} aria-label={t('settings.providers.title')}>
        <h3 className={sectionHeadingClass}>{t('settings.providers.title')}</h3>
        <p className="text-xs text-[var(--muted-foreground)]">{t('settings.providers.intro')}</p>
        <div className="space-y-4">
          {current.items.map((item) => (
            <ProviderCard key={item.provider} devUser={devUser} item={item} onChange={setView} />
          ))}
        </div>
      </section>
    </div>
  );
}

function ProviderCard({ devUser, item, onChange }: {
  devUser: string; item: ProviderKeyView; onChange: (view: ProviderKeysView) => void;
}) {
  const { t, i18n } = useTranslation();
  const [value, setValue] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [removing, setRemoving] = useState(false);
  const inputId = `provider-key-${item.provider}`;
  const errorId = `${inputId}-error`;
  const name = item.label;

  const save = async () => {
    const key = value.trim();
    if (!key) return;
    setSaving(true);
    setError(null);
    // Khóa chỉ nằm trong ô nhập tới lúc gửi; gửi xong (đạt hay không) đều xóa, không giữ trong state.
    setValue('');
    try {
      const next = await saveProviderKey(item.provider, key, { devUser });
      onChange(next);
      const saved = next.items.find((entry) => entry.provider === item.provider);
      toastSuccess(t('settings.providers.saved', { name, last4: saved?.last4 ?? '' }));
    } catch (cause) {
      setError(asApiError(cause));
    } finally {
      setSaving(false);
    }
  };

  const status = statusOf(item);
  return (
    <article className="space-y-3 rounded-lg border border-[var(--border)] p-4" aria-label={name}>
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-sm font-semibold">{name}</h4>
        <span className={`badge ${status.tone}`}>{t(`settings.providers.status.${status.id}`, { last4: item.last4 ?? '' })}</span>
      </header>
      <p className="text-xs text-[var(--muted-foreground)]">
        {t(`settings.providers.explain.${status.id}`, { name })}
        {item.configured && item.validated_at && (
          <> {t('settings.providers.checkedAt', { when: formatDateTime(item.validated_at, i18n.language) })}</>
        )}
      </p>
      {item.status === 'invalid' && (
        <InlineAlert severity="error">
          {t('settings.providers.rejectedAtRun', { name })}
          {item.last_error && <span className="mt-0.5 block mono text-xs">{item.last_error}</span>}
        </InlineAlert>
      )}
      <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => { event.preventDefault(); void save(); }}>
        <label className={`${fieldClass} min-w-0 flex-1`} htmlFor={inputId}>
          <span className="block">{t(item.configured ? 'settings.providers.replaceLabel' : 'settings.providers.keyLabel', { name })}</span>
          <input id={inputId} className="control w-full mono" type="password" autoComplete="off" spellCheck={false}
            placeholder={item.provider === 'anthropic' ? 'sk-ant-…' : 'sk-…'} value={value} disabled={saving}
            aria-invalid={Boolean(error)} aria-describedby={error ? errorId : undefined}
            onChange={(event) => setValue(event.target.value)} />
        </label>
        <button type="submit" className="btn primary" disabled={saving || !value.trim()}>
          {saving ? t('settings.providers.checking') : t('settings.providers.saveAndCheck')}
        </button>
        {item.configured && (
          <button type="button" className="btn" disabled={saving} onClick={() => setRemoving(true)}>
            {t('settings.providers.remove')}
          </button>
        )}
      </form>
      {error && (
        <div id={errorId}>
          {KEY_ERRORS.has(error.code)
            ? <InlineAlert severity="error" live="alert">{t(`settings.providers.errors.${error.code}`, { name })}</InlineAlert>
            : <ApiErrorBanner error={error} />}
        </div>
      )}
      {removing && (
        <RemoveDialog devUser={devUser} item={item} onClose={() => setRemoving(false)}
          onDone={(next) => { setRemoving(false); onChange(next); }} />
      )}
    </article>
  );
}

type StatusId = 'own' | 'invalid' | 'platform' | 'none';

function statusOf(item: ProviderKeyView): { id: StatusId; tone: string } {
  if (item.status === 'active') return { id: 'own', tone: 'green' };
  if (item.status === 'invalid') return { id: 'invalid', tone: 'red' };
  return item.platform_key ? { id: 'platform', tone: '' } : { id: 'none', tone: 'amber' };
}

function RemoveDialog({ devUser, item, onClose, onDone }: {
  devUser: string; item: ProviderKeyView; onClose: () => void; onDone: (view: ProviderKeysView) => void;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const confirm = async () => {
    setBusy(true);
    setError(null);
    try {
      onDone(await removeProviderKey(item.provider, { devUser }));
    } catch (cause) {
      setError(asApiError(cause));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal isOpen onClose={onClose} size="sm" title={t('settings.providers.removeTitle', { name: item.label })}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('settings.providers.cancel')}</button>
          <button type="button" className="btn danger" disabled={busy} onClick={() => void confirm()}>
            {t('settings.providers.confirmRemove')}
          </button>
        </>
      )}>
      <p className="text-sm">
        {t(item.platform_key ? 'settings.providers.removeBodyPlatform' : 'settings.providers.removeBodyNone',
          { name: item.label, last4: item.last4 ?? '' })}
      </p>
      {error && <div className="mt-2"><ApiErrorBanner error={error} /></div>}
    </Modal>
  );
}
