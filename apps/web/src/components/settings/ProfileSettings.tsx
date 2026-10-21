import { useTranslation } from 'react-i18next';
import { LogOut } from 'lucide';
import { useDirectory } from '../../api/useDirectory';
import { MorphIcon } from '../common/MorphIcon';
import { PersonAvatar } from '../workspace/MessageRow';
import { useRefDisplay } from '../workspace/identityDisplay';
import { sectionClass, sectionHeadingClass } from '../workspace/AgentFormParts';
import { useAccount } from './accountContext';

/**
 * Mục "Hồ sơ" (Spec 140 §4): ai đang đăng nhập, bằng cách nào, ở tổ chức nào, vị trí và tuyến báo cáo trong danh bạ.
 * Tên, vị trí và tuyến báo cáo do admin quản lý (Template › People), nên ở đây chỉ xem; có nút đăng xuất.
 */
export function ProfileSettings() {
  const { t } = useTranslation();
  const account = useAccount();
  const { members } = useDirectory();
  const display = useRefDisplay();
  if (!account) return null;
  const { devUser, persona, authMethod, googleEmail, orgs, onLogout } = account;
  const member = members.get(devUser);
  const currentOrg = orgs.find((org) => org.current) ?? orgs[0];
  const supervisor = member?.reports_to ?? member?.supervisor_ref ?? null;
  const rows: Array<[string, string]> = [
    [t('settings.profile.email'), googleEmail ?? member?.google_email ?? t('settings.profile.noEmail')],
    [t('settings.profile.signIn'), t(`settings.profile.methods.${authMethod}`)],
    ...(currentOrg ? [[t('settings.profile.org'), currentOrg.name] as [string, string]] : []),
    ...(member?.position ? [[t('settings.profile.position'), member.position] as [string, string]] : []),
    ...(supervisor ? [[t('settings.profile.reportsTo'), display(supervisor).label] as [string, string]] : []),
  ];

  return (
    <div className="max-w-2xl space-y-8">
      <section className={sectionClass} aria-label={t('settings.profile.title')}>
        <h3 className={sectionHeadingClass}>{t('settings.profile.title')}</h3>
        <div className="flex items-center gap-3">
          <PersonAvatar refId={devUser} size={48} />
          <div className="min-w-0">
            <div className="truncate text-base font-semibold">{member?.display_name ?? persona.full}</div>
            {member?.position && <div className="truncate text-sm text-[var(--muted-foreground)]">{member.position}</div>}
          </div>
        </div>
        <dl className="divide-y divide-[var(--border)] rounded-lg border border-[var(--border)]">
          {rows.map(([label, value]) => (
            <div key={label} className="flex flex-col gap-0.5 px-4 py-3 text-sm sm:flex-row sm:items-baseline sm:gap-4">
              <dt className="text-[var(--muted-foreground)] sm:w-40 sm:flex-none">{label}</dt>
              <dd className="min-w-0 break-words font-medium">{value}</dd>
            </div>
          ))}
        </dl>
        <p className="text-xs text-[var(--muted-foreground)]">{t('settings.profile.managedByAdmin')}</p>
      </section>
      <section className={sectionClass} aria-label={t('settings.profile.signOutTitle')}>
        <h3 className={sectionHeadingClass}>{t('settings.profile.signOutTitle')}</h3>
        <p className="text-xs text-[var(--muted-foreground)]">{t('settings.profile.signOutIntro')}</p>
        <button type="button" className="btn inline-flex items-center gap-2" onClick={onLogout}>
          <MorphIcon icon={LogOut} size={16} />
          {t('auth.logout')}
        </button>
      </section>
    </div>
  );
}
