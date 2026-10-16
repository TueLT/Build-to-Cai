import { useId } from 'react';

/**
 * Logo cAI Workspace — phương án 02 "Signature c" (bộ logo 15/10/2026; bản tĩnh và icon ở `public/brand/`, favicon ở `public/`).
 *
 * - Chữ đen (cAI + Workspace) dùng `currentColor`: đổi màu theo theme bằng CSS `color` (vd. `text-[var(--foreground)]`).
 * - Chữ C loang màu và chữ c nét đứt giữ nguyên màu thương hiệu.
 * - Id của clipPath/filter riêng cho từng instance (đặt nhiều logo trên một trang không lẫn nhau).
 */
type Props = {
  /** `lockup` = chữ C + cAI Workspace; `mark` = chỉ chữ C + con trỏ; `wordmark` = chỉ chữ Workspace. */
  variant?: 'lockup' | 'mark' | 'wordmark';
  /** Chiều cao; chiều rộng tự tính theo tỉ lệ. */
  height?: number | string;
  className?: string;
  /** Tên đọc được; `null` = chỉ để trang trí (aria-hidden), khi bên cạnh đã có tên. */
  title?: string | null;
};

const BRAND = {
  coral: '#FF5A3C',
  sun: '#FFB423',
  mint: '#14B88A',
  blue: '#2563EB',
};

function WorkspaceLetters({ bandId }: { bandId: string }) {
  const stroke = {
    fill: 'none',
    strokeWidth: 4.6,
    strokeLinecap: 'butt' as const,
    strokeLinejoin: 'miter' as const,
    strokeMiterlimit: 20,
  };
  return (
    <>
      <g {...stroke} stroke="currentColor">
        {/* o r s p a e */}
        <path d="M228.9,54a9.7,9.7 0 1,0 19.4,0a9.7,9.7 0 1,0 -19.4,0" />
        <path d="M257,66V53.51A9.21,9.21 0 0,1 266.21,44.3h1.2" />
        <path d="M303.5,46.82C302.15,44.88 300.49,44.3 298.62,44.3C295.5,44.3 293.62,46.63 293.62,49.54C293.62,53.03 296.01,53.61 298.62,54.39C301.53,55.16 303.61,56.13 303.61,59.04C303.61,61.76 301.53,63.7 298.62,63.7C296.43,63.7 294.46,62.54 293.52,60.21" />
        <path d="M313.02,54a9.7,9.7 0 1,0 19.4,0a9.7,9.7 0 1,0 -19.4,0" />
        <path d="M313.02,42V75" />
        <path d="M341.62,54a9.7,9.7 0 1,0 19.4,0a9.7,9.7 0 1,0 -19.4,0" />
        <path d="M361.02,42V66" />
        <path d="M396.82,54H416.22A9.7,9.7 0 1,0 413.72,60.49" />
        {/* W k — cắt bằng đầu nét theo dải chữ */}
        <g clipPath={`url(#${bandId})`}>
          <path d="M192.8,28L202,72L210,39L218,72L227.2,28" />
          <path d="M273.31,34V66" />
          <path d="M290.01,39L273.31,57.5" />
          <path d="M276.51,52.5L289.01,69" />
        </g>
      </g>
      {/* chữ c = chữ C nét đứt của logo thu nhỏ, khe hở 13° */}
      <g {...stroke}>
        <path d="M387.12,47.51A9.7,9.7 0 0,0 378.02,44.49" stroke={BRAND.coral} />
        <path d="M375.93,45.16A9.7,9.7 0 0,0 370.28,52.9" stroke={BRAND.sun} />
        <path d="M370.28,55.1A9.7,9.7 0 0,0 375.93,62.84" stroke={BRAND.mint} />
        <path d="M378.02,63.51A9.7,9.7 0 0,0 387.12,60.49" stroke={BRAND.blue} />
      </g>
    </>
  );
}

export function CaiWorkspaceLogo({ variant = 'lockup', height = 40, className, title }: Props) {
  // useId của React có ký tự không hợp lệ trong `url(#…)` (`:`, `«»`): chỉ giữ chữ, số, gạch.
  const uid = `cai${useId().replace(/[^a-zA-Z0-9_-]/g, '')}`;
  const ids = { band: `${uid}-band`, mark: `${uid}-mark`, bleed: `${uid}-bleed`, grain: `${uid}-grain` };
  const label = title === undefined ? (variant === 'wordmark' ? 'Workspace' : variant === 'mark' ? 'cAI' : 'cAI Workspace') : title;
  const a11y = label === null
    ? { 'aria-hidden': true as const, focusable: 'false' as const }
    : { role: 'img', 'aria-label': label };

  const bandClip = (
    <clipPath id={ids.band}>
      <rect x="0" y="34" width="2000" height="32" />
    </clipPath>
  );

  if (variant === 'wordmark') {
    return (
      <svg viewBox="190 30 233 48" height={height} className={className} xmlns="http://www.w3.org/2000/svg" {...a11y}>
        {label && <title>{label}</title>}
        <defs>{bandClip}</defs>
        <WorkspaceLetters bandId={ids.band} />
      </svg>
    );
  }

  const isMark = variant === 'mark';
  return (
    <svg viewBox={isMark ? '8 8 84 84' : '0 0 428 100'} height={height} className={className} xmlns="http://www.w3.org/2000/svg" {...a11y}>
      {label && <title>{label}</title>}
      <defs>
        {bandClip}
        {/* hình chữ C năm nét + con trỏ */}
        <clipPath id={ids.mark}>
          <path d="M74.63 81.52A40 40 0 0 1 48.05 89.95L48.63 77.97A28 28 0 0 0 67.24 72.06Z" />
          <path d="M39.11 88.49A40 40 0 0 1 16.61 72.02L26.62 65.41A28 28 0 0 0 42.38 76.94Z" />
          <path d="M12.51 63.94A40 40 0 0 1 12.51 36.06L23.76 40.24A28 28 0 0 0 23.76 59.76Z" />
          <path d="M16.61 27.98A40 40 0 0 1 39.11 11.51L42.38 23.06A28 28 0 0 0 26.62 34.59Z" />
          <path d="M48.05 10.05A40 40 0 0 1 74.63 18.48L67.24 27.94A28 28 0 0 0 48.63 22.03Z" />
          <rect x="77.5" y="25" width="11" height="50" />
        </clipPath>
        {/* màu loang */}
        <filter id={ids.bleed} x="-30%" y="-30%" width="160%" height="160%">
          <feTurbulence type="fractalNoise" baseFrequency="0.035" numOctaves={3} seed={7} result="n" />
          <feGaussianBlur in="SourceGraphic" stdDeviation={9} result="b" />
          <feDisplacementMap in="b" in2="n" scale={38} xChannelSelector="R" yChannelSelector="G" />
        </filter>
        {/* hạt nhiễu */}
        <filter id={ids.grain}>
          <feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves={2} seed={10} />
          <feColorMatrix values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 0.22 0" />
          <feComposite in2="SourceGraphic" operator="in" />
        </filter>
      </defs>

      <g clipPath={`url(#${ids.mark})`}>
        <rect width="100" height="100" fill={BRAND.sun} />
        <g filter={`url(#${ids.bleed})`}>
          <circle cx="22" cy="78" r="34" fill={BRAND.coral} />
          <circle cx="18" cy="30" r="30" fill={BRAND.sun} />
          <circle cx="52" cy="10" r="26" fill={BRAND.mint} />
          <circle cx="84" cy="42" r="30" fill={BRAND.blue} />
          <circle cx="70" cy="86" r="26" fill={BRAND.coral} />
          <circle cx="88" cy="70" r="18" fill={BRAND.blue} />
        </g>
        <rect width="100" height="100" fill="#000" filter={`url(#${ids.grain})`} />
      </g>

      {!isMark && (
        <>
          {/* cAI */}
          <path
            fill="currentColor"
            d="M127.4921875 66.478515625C133.25 66.478515625 137.310546875 63.36328125 138.212890625 58.314453125L132.21875 57.21875C131.703125 59.818359375 130.048828125 61.408203125 127.556640625 61.408203125C124.119140625 61.408203125 122.314453125 58.37890625 122.314453125 54.08203125C122.314453125 49.7421875 124.119140625 46.755859375 127.556640625 46.755859375C130.048828125 46.755859375 131.638671875 48.302734375 132.17578125 50.794921875L138.169921875 49.677734375C137.267578125 44.736328125 133.185546875 41.685546875 127.4921875 41.685546875C120.251953125 41.685546875 115.740234375 46.669921875 115.740234375 54.103515625C115.740234375 61.494140625 120.251953125 66.478515625 127.4921875 66.478515625ZM138.578984375 66.005859375H145.81921875L148.203984375 58.572265625H159.56921875L162.039921875 66.005859375H169.323125L158.10828125 33.994140625H149.51453125ZM149.836796875 53.4375 150.760625 50.55859375C151.727421875 47.3359375 152.672734375 43.533203125 153.746953125 39.12890625C154.864140625 43.490234375 155.87390625 47.271484375 156.90515625 50.55859375L157.871953125 53.4375ZM178.948984375 33.994140625H172.39625V66.005859375H178.948984375Z"
          />
          <WorkspaceLetters bandId={ids.band} />
        </>
      )}
    </svg>
  );
}
