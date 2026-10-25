import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { useTranslation } from 'react-i18next';
import { Check, Cloud, Laptop } from 'lucide';
import {
  asApiError, getConversationComputerDevice, listComputerDevices, selectConversationComputerDevice,
  type ConversationDeviceView,
} from '../../../api/client';
import { draftDevice, setDraftDevice, subscribeDraftDevice } from '../../../api/computerDeviceDraft';
import { useApiResource } from '../../../api/useApiResource';
import { MorphIcon } from '../../common/MorphIcon';
import { toastApiError } from '../../common/Toaster';

const DEVICES_REFRESH_MS = 60000;

/**
 * Chip "máy tính" cạnh ô nhập (Spec 173 §5): agent mở trình duyệt trên máy cloud hay trên máy của chính người dùng cho
 * hội thoại này. Chỉ hiện khi người dùng đã ghép ít nhất một máy (Cài đặt › Máy tính của agent). Hội thoại chưa có thì
 * lựa chọn được giữ và áp ngay khi hội thoại được tạo, trước tin nhắn đầu tiên (`computerDeviceDraft`).
 */
export function ComputerDeviceChip({ conversationId, devUser }: { conversationId: string | null; devUser: string }) {
  const { t } = useTranslation();
  const devices = useApiResource((signal) => listComputerDevices({ devUser, signal }), [devUser], DEVICES_REFRESH_MS,
    `computer:devices:${devUser}`);
  const hasDevices = (devices.data?.items.length ?? 0) > 0;
  const choice = useApiResource(
    (signal) => (conversationId && hasDevices ? getConversationComputerDevice(conversationId, { devUser, signal })
      : Promise.resolve(null)),
    [conversationId, devUser, hasDevices]);
  const [view, setView] = useState<ConversationDeviceView | null>(null);
  const draft = useSyncExternalStore(subscribeDraftDevice, () => draftDevice(devUser));
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  useEffect(() => setView(null), [conversationId]);
  useEffect(() => setView(choice.data ?? null), [choice.data]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      setOpen(false);
      buttonRef.current?.focus();
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  const items = devices.data?.items ?? [];
  const choices: ConversationDeviceView | null = conversationId ? view
    : { device: items.find((item) => item.device_id === draft) ?? null, devices: items };
  if (!hasDevices || !choices) return null;
  const current = choices.device;
  const pick = async (deviceId: string | null) => {
    setOpen(false);
    if ((current?.device_id ?? null) === deviceId) return;
    if (!conversationId) {
      setDraftDevice(devUser, deviceId);
      return;
    }
    setSaving(true);
    try {
      setView(await selectConversationComputerDevice(conversationId, deviceId, { devUser }));
    } catch (cause) {
      toastApiError(asApiError(cause));
    } finally {
      setSaving(false);
    }
  };
  const label = current ? t('computer.device.chip.device', { name: current.name }) : t('computer.device.chip.cloud');

  return (
    <div ref={rootRef} className="relative flex-none">
      <button ref={buttonRef} type="button" data-testid="computer-device-chip" disabled={saving}
        aria-haspopup="menu" aria-expanded={open}
        aria-label={t('computer.device.chip.label', { current: label })} title={label}
        onClick={() => setOpen((value) => !value)}
        className="flex h-7 max-w-44 flex-none items-center gap-1 rounded-full px-2.5 text-xs font-medium text-[var(--muted-foreground)] transition hover:bg-[var(--secondary)] hover:text-[var(--foreground)] disabled:opacity-60">
        <MorphIcon icon={current ? Laptop : Cloud} size={12} className="flex-none" />
        <span className="truncate">{current ? current.name : t('computer.device.chip.cloudShort')}</span>
        {current && !current.online && <span className="h-1.5 w-1.5 flex-none rounded-full bg-[var(--amber)]" aria-hidden="true" />}
      </button>
      {open && (
        <div role="menu" aria-label={t('computer.device.chip.menu')}
          className="absolute bottom-9 right-0 z-20 w-64 overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--card)] p-1.5 shadow-lg">
          <p className="px-3 pb-1 pt-1.5 text-xs text-[var(--muted-foreground)]">{t('computer.device.chip.menuIntro')}</p>
          <MenuChoice selected={!current} icon={Cloud} label={t('computer.device.chip.cloud')}
            hint={t('computer.device.chip.cloudHint')} onPick={() => void pick(null)} />
          {choices.devices.map((device) => (
            <MenuChoice key={device.device_id} selected={current?.device_id === device.device_id} icon={Laptop}
              label={device.name} onPick={() => void pick(device.device_id)}
              hint={t(device.online ? 'computer.device.chip.online' : 'computer.device.chip.offline')} />
          ))}
        </div>
      )}
    </div>
  );
}

function MenuChoice({ selected, icon, label, hint, onPick }: {
  selected: boolean;
  icon: typeof Laptop;
  label: string;
  hint: string;
  onPick: () => void;
}) {
  return (
    <button type="button" role="menuitemradio" aria-checked={selected} onClick={onPick}
      className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm text-[var(--foreground)] transition hover:bg-[var(--secondary)]">
      <MorphIcon icon={icon} size={16} className="flex-none text-[var(--muted-foreground)]" />
      <span className="min-w-0 flex-1">
        <span className="block truncate">{label}</span>
        <span className="block truncate text-xs text-[var(--muted-foreground)]">{hint}</span>
      </span>
      {selected && <MorphIcon icon={Check} size={14} className="flex-none" />}
    </button>
  );
}
