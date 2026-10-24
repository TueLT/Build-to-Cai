import React from 'react';
import { useTranslation } from 'react-i18next';
import { Modal } from '../common/Modal';
import { modKeyLabel } from '../../lib/hotkeys';

/**
 * Danh sách phím tắt (Spec 140 D5, §3; north-star NV-2), mở bằng `?`, từ bảng lệnh hoặc menu Trợ giúp. Nhãn phím bổ
 * trợ theo hệ điều hành (⌘ trên macOS, Ctrl nơi khác).
 */
export function ShortcutsDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { t } = useTranslation();
  const mod = modKeyLabel();
  const groups: { title: string; rows: { keys: string[][]; label: string }[] }[] = [
    { title: t('shortcuts.groups.general'), rows: [
      { keys: [[mod, 'K']], label: t('shortcuts.palette') },
      { keys: [['?']], label: t('shortcuts.list') },
      { keys: [['/']], label: t('shortcuts.composer') },
      { keys: [['N']], label: t('shortcuts.newConversation') },
      { keys: [['Esc']], label: t('shortcuts.close') },
    ] },
    { title: t('shortcuts.groups.goTo'), rows: [
      { keys: [['G'], ['H']], label: t('nav.workspace') },
      { keys: [['G'], ['I']], label: t('nav.inbox') },
      { keys: [['G'], ['T']], label: t('nav.tasks') },
      { keys: [['G'], ['M']], label: t('nav.members') },
      { keys: [['G'], ['S']], label: t('nav.settings') },
    ] },
    { title: t('shortcuts.groups.chat'), rows: [
      { keys: [['Enter']], label: t('shortcuts.send') },
      { keys: [['Shift', 'Enter']], label: t('shortcuts.newLine') },
      { keys: [['@']], label: t('shortcuts.mention') },
      { keys: [[mod, 'D']], label: t('shortcuts.dictation') },
    ] },
  ];
  return (
    <Modal isOpen={open} onClose={onClose} title={t('shortcuts.title')} description={t('shortcuts.intro')} size="md">
      <div className="space-y-5">
        {groups.map((group) => (
          <section key={group.title} aria-label={group.title}>
            <h3 className="mb-2 text-xs font-medium text-[var(--muted-foreground)]">{group.title}</h3>
            <dl className="divide-y divide-[var(--border)] rounded-md border border-[var(--border)]">
              {group.rows.map((row) => (
                <div key={row.label} className="flex items-center justify-between gap-3 px-3 py-2">
                  <dt className="text-sm">{row.label}</dt>
                  <dd className="flex flex-none items-center gap-1 text-xs text-[var(--muted-foreground)]">
                    {row.keys.map((combo, index) => (
                      <React.Fragment key={index}>
                        {index > 0 && <span>{t('shortcuts.then')}</span>}
                        {combo.map((key) => (
                          <kbd key={key} className="min-w-[22px] rounded border border-[var(--border)] bg-[var(--secondary)] px-1.5 py-0.5 text-center font-sans text-[11px] text-[var(--foreground)]">
                            {key}
                          </kbd>
                        ))}
                      </React.Fragment>
                    ))}
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
      </div>
    </Modal>
  );
}
