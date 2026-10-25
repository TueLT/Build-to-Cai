import { useEffect, useRef, useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { Download, Globe, Laptop, Pencil, Plus, Trash2, Unplug } from 'lucide';
import {
  asApiError, createComputerDevicePairing, downloadComputerHelper, listComputerDevices, listComputerDeviceSites,
  removeComputerDeviceSite, renameComputerDevice, revokeComputerDevice,
  type ComputerDeviceView, type DevicePairingView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { formatRelativeTime, formatTime } from '../../lib/locale';
import { saveBlob } from '../../lib/saveBlob';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion } from '../common/Loading';
import { Modal } from '../common/Modal';
import { MorphIcon } from '../common/MorphIcon';
import { toastApiError, toastSuccess } from '../common/Toaster';
import { sectionClass, sectionHeadingClass } from '../workspace/AgentFormParts';

const DEVICES_REFRESH_MS = 15000;
const PAIRING_POLL_MS = 3000;
const PLATFORMS = new Set(['windows', 'macos', 'linux']);

/** Nhãn hệ điều hành của helper (`windows-amd64` → "Windows"). */
export function platformLabel(t: (key: string) => string, platform: string | null | undefined): string {
  const system = (platform ?? '').split('-')[0];
  return PLATFORMS.has(system) ? t(`settings.computer.devices.platform.${system}`) : platform ?? '';
}

/**
 * Cài đặt › Máy tính của agent › Máy tính của bạn (Spec 173 §2, §6, PC-11): ghép máy bằng `cai-helper` (mã một lần), xem
 * máy đang bật hay tắt, đổi tên, site luôn cho phép trên từng máy, ngắt máy (helper xoá token và hồ sơ trình duyệt trên
 * máy đó). Chỉ máy của chính người dùng. Ngắt máy kết thúc các phiên đang chạy trên máy đó (`onRevoked`: đọc lại danh
 * sách phiên).
 */
export function ComputerDevices({ devUser, onRevoked }: { devUser: string; onRevoked?: () => void }) {
  const { t } = useTranslation();
  const devices = useApiResource((signal) => listComputerDevices({ devUser, signal }), [devUser], DEVICES_REFRESH_MS,
    `computer:devices:${devUser}`);
  const [pairing, setPairing] = useState<DevicePairingView | null>(null);
  const [revoking, setRevoking] = useState<ComputerDeviceView | null>(null);
  const [busy, setBusy] = useState(false);
  const items = devices.data?.items ?? [];

  const connect = async () => {
    setBusy(true);
    try {
      setPairing(await createComputerDevicePairing({ devUser }));
    } catch (cause) {
      toastApiError(asApiError(cause));
    } finally {
      setBusy(false);
    }
  };
  const revoke = async (device: ComputerDeviceView) => {
    setBusy(true);
    try {
      await revokeComputerDevice(device.device_id, { devUser });
      setRevoking(null);
      devices.reload();
      onRevoked?.();
      toastSuccess(t('settings.computer.devices.revoked', { name: device.name }));
    } catch (cause) {
      toastApiError(asApiError(cause));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className={sectionClass} aria-label={t('settings.computer.devices.title')}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className={sectionHeadingClass}>{t('settings.computer.devices.title')}</h3>
        <button type="button" className="btn text-xs" disabled={busy} onClick={() => void connect()}
          data-testid="computer-device-connect">
          <MorphIcon icon={Plus} size={14} /> {t('settings.computer.devices.connect')}
        </button>
      </div>
      <p className="text-xs text-[var(--muted-foreground)]">{t('settings.computer.devices.intro')}</p>
      {devices.error && <ApiErrorBanner error={devices.error} onRetry={devices.reload} />}
      {devices.loading && !devices.data && <LoadingRegion loading label={t('settings.loading')} />}
      {devices.data && items.length === 0 && (
        <p className="text-xs text-[var(--muted-foreground)]">{t('settings.computer.devices.empty')}</p>
      )}
      {items.length > 0 && (
        <ul className="divide-y divide-[var(--border)] rounded-lg border border-[var(--border)]" data-testid="computer-devices">
          {items.map((device) => (
            <DeviceRow key={device.device_id} device={device} devUser={devUser} onChanged={devices.reload}
              onRevoke={() => setRevoking(device)} />
          ))}
        </ul>
      )}
      {pairing && (
        <PairingDialog pairing={pairing} devUser={devUser} known={items.map((item) => item.device_id)}
          onClose={() => setPairing(null)} onPaired={(device) => {
            setPairing(null);
            devices.reload();
            toastSuccess(t('settings.computer.devices.paired', { name: device.name }));
          }} />
      )}
      <Modal isOpen={revoking !== null} onClose={() => setRevoking(null)} size="sm"
        title={t('settings.computer.devices.revokeTitle', { name: revoking?.name ?? '' })}
        footer={(
          <>
            <button type="button" className="btn ghost text-xs" onClick={() => setRevoking(null)}>{t('computer.cancel')}</button>
            <button type="button" className="btn danger text-xs" disabled={busy} onClick={() => revoking && void revoke(revoking)}
              data-testid="computer-device-revoke-confirm">
              {t('settings.computer.devices.revoke')}
            </button>
          </>
        )}>
        <p className="text-sm">{t('settings.computer.devices.revokeBody')}</p>
      </Modal>
    </section>
  );
}

function DeviceRow({ device, devUser, onChanged, onRevoke }: {
  device: ComputerDeviceView;
  devUser: string;
  onChanged: () => void;
  onRevoke: () => void;
}) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(device.name);
  const [saving, setSaving] = useState(false);
  const [showSites, setShowSites] = useState(false);
  const platform = platformLabel(t, device.platform);
  const seen = device.online ? t('settings.computer.devices.online')
    : device.last_seen_at ? t('settings.computer.devices.lastSeen', { when: formatRelativeTime(device.last_seen_at) })
      : t('settings.computer.devices.neverConnected');

  const save = async () => {
    const value = name.trim();
    if (!value || value === device.name) {
      setEditing(false);
      setName(device.name);
      return;
    }
    setSaving(true);
    try {
      await renameComputerDevice(device.device_id, value, { devUser });
      setEditing(false);
      onChanged();
    } catch (cause) {
      toastApiError(asApiError(cause));
    } finally {
      setSaving(false);
    }
  };

  return (
    <li className="space-y-2 px-3 py-2.5 text-sm" data-testid="computer-device" data-online={device.online}>
      <div className="flex flex-wrap items-center gap-2">
        <MorphIcon icon={Laptop} size={16} className="flex-none text-[var(--muted-foreground)]" />
        {editing ? (
          <form className="flex min-w-0 flex-1 items-center gap-2" onSubmit={(event) => { event.preventDefault(); void save(); }}>
            <input className="control min-w-0 flex-1" value={name} maxLength={80} autoFocus
              aria-label={t('settings.computer.devices.nameLabel')} onChange={(event) => setName(event.target.value)}
              onKeyDown={(event) => { if (event.key === 'Escape') { setEditing(false); setName(device.name); } }} />
            <button type="submit" className="btn text-xs" disabled={saving}>{t('settings.computer.devices.save')}</button>
          </form>
        ) : (
          <span className="min-w-0 flex-1">
            <span className="block font-medium">{device.name}</span>
            <span className="block truncate text-xs text-[var(--muted-foreground)]">
              {[platform, seen].filter(Boolean).join(' · ')}
            </span>
          </span>
        )}
        <span className={`badge flex-none ${device.online ? 'green' : ''}`}>
          {t(device.online ? 'settings.computer.devices.on' : 'settings.computer.devices.off')}
        </span>
        {!editing && (
          <button type="button" className="icon-button" onClick={() => setEditing(true)}
            aria-label={t('settings.computer.devices.rename', { name: device.name })}>
            <MorphIcon icon={Pencil} size={14} />
          </button>
        )}
        <button type="button" className="btn ghost text-xs" aria-expanded={showSites}
          onClick={() => setShowSites((value) => !value)}>
          <MorphIcon icon={Globe} size={14} /> {t('settings.computer.devices.sites')}
        </button>
        <button type="button" className="btn ghost text-xs" onClick={onRevoke}
          aria-label={t('settings.computer.devices.revokeOne', { name: device.name })}>
          <MorphIcon icon={Unplug} size={14} /> {t('settings.computer.devices.revoke')}
        </button>
      </div>
      {showSites && <DeviceSites device={device} devUser={devUser} />}
    </li>
  );
}

function DeviceSites({ device, devUser }: { device: ComputerDeviceView; devUser: string }) {
  const { t } = useTranslation();
  const sites = useApiResource((signal) => listComputerDeviceSites(device.device_id, { devUser, signal }),
    [device.device_id, devUser]);
  const [busy, setBusy] = useState(false);
  const remove = async (site: string) => {
    setBusy(true);
    try {
      await removeComputerDeviceSite(device.device_id, site, { devUser });
      sites.reload();
    } catch (cause) {
      toastApiError(asApiError(cause));
    } finally {
      setBusy(false);
    }
  };
  const items = sites.data?.items ?? [];
  return (
    <div className="ms-6 space-y-1.5" data-testid="computer-device-sites">
      <p className="text-xs text-[var(--muted-foreground)]">{t('settings.computer.devices.sitesIntro')}</p>
      {sites.error && <ApiErrorBanner error={sites.error} onRetry={sites.reload} />}
      {sites.data && items.length === 0 && (
        <p className="text-xs text-[var(--muted-foreground)]">{t('settings.computer.devices.sitesEmpty')}</p>
      )}
      {items.length > 0 && (
        <ul className="flex flex-wrap gap-1.5">
          {items.map((item) => (
            <li key={item.site} className="flex items-center gap-1 rounded-md border border-[var(--border)] ps-2 text-xs mono">
              {item.site}
              <button type="button" className="icon-button" disabled={busy} onClick={() => void remove(item.site)}
                aria-label={t('settings.computer.devices.siteRemove', { site: item.site })}>
                <MorphIcon icon={Trash2} size={12} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Ba bước ghép máy: tải helper, `pair` với mã một lần, `run`. Đọc lại danh sách máy tới khi máy mới xuất hiện. */
function PairingDialog({ pairing, devUser, known, onClose, onPaired }: {
  pairing: DevicePairingView;
  devUser: string;
  known: string[];
  onClose: () => void;
  onPaired: (device: ComputerDeviceView) => void;
}) {
  const { t } = useTranslation();
  const [downloading, setDownloading] = useState(false);
  const knownRef = useRef(new Set(known));
  const pairedRef = useRef(onPaired);
  pairedRef.current = onPaired;
  const server = window.location.origin;
  const pairCommand = `python cai-helper.pyz pair --server ${server} --code ${pairing.code}`;
  const runCommand = 'python cai-helper.pyz run';

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setInterval(() => {
      listComputerDevices({ devUser, signal: controller.signal }).then((result) => {
        const added = result.items.find((item) => !knownRef.current.has(item.device_id));
        if (added) pairedRef.current(added);
      }, () => undefined);
    }, PAIRING_POLL_MS);
    return () => {
      window.clearInterval(timer);
      controller.abort();
    };
  }, [devUser]);

  const download = async () => {
    setDownloading(true);
    try {
      saveBlob(await downloadComputerHelper({ devUser }), 'cai-helper.pyz');
    } catch (cause) {
      toastApiError(asApiError(cause));
    } finally {
      setDownloading(false);
    }
  };

  return (
    <Modal isOpen onClose={onClose} size="md" title={t('settings.computer.devices.pairTitle')}
      footer={<button type="button" className="btn ghost text-xs" onClick={onClose}>{t('common.close')}</button>}>
      <ol className="list-decimal space-y-4 ps-5 text-sm" data-testid="computer-device-pairing">
        <li className="space-y-1.5">
          <p>{t('settings.computer.devices.step1')}</p>
          <button type="button" className="btn text-xs" disabled={downloading} onClick={() => void download()}
            data-testid="computer-helper-download">
            <MorphIcon icon={Download} size={14} /> {t('settings.computer.devices.download')}
          </button>
        </li>
        <li className="space-y-1.5">
          <p>{t('settings.computer.devices.step2')}</p>
          <CommandLine label={t('settings.computer.devices.pairCommand')} value={pairCommand} />
          <p className="text-xs text-[var(--muted-foreground)]" data-testid="computer-pairing-code">
            {t('settings.computer.devices.codeExpires', { code: pairing.code, time: formatTime(pairing.expires_at) })}
          </p>
        </li>
        <li className="space-y-1.5">
          <p>{t('settings.computer.devices.step3')}</p>
          <CommandLine label={t('settings.computer.devices.runCommand')} value={runCommand} />
        </li>
      </ol>
      <p className="mt-4 text-xs text-[var(--muted-foreground)]">
        <Trans i18nKey="settings.computer.devices.pairNote"
          components={{ code: <code className="mono whitespace-nowrap" /> }} />
      </p>
      <p className="mt-2 text-xs text-[var(--muted-foreground)]" role="status">{t('settings.computer.devices.waiting')}</p>
    </Modal>
  );
}

function CommandLine({ label, value }: { label: string; value: string }) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch { /* chép tay từ ô */ }
  };
  return (
    <div className="flex items-start gap-2">
      <code className="mono min-w-0 flex-1 break-words rounded border border-[var(--border)] bg-[var(--secondary)] p-2 text-xs">{value}</code>
      <button type="button" className="btn ghost flex-none text-xs" onClick={() => void copy()}
        aria-label={t('settings.computer.devices.copy', { what: label })}>
        {copied ? t('settings.computer.devices.copied') : t('settings.computer.devices.copyShort')}
      </button>
    </div>
  );
}
