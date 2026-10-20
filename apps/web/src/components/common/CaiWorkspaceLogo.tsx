import { useId } from 'react';

/**
 * Logo cAI Workspace — phương án 04 "Lời nói", chữ nét đơn "Signature" (20/10/2026; bản tĩnh ở `public/brand/`, favicon và icon app ở `public/`).
 *
 * - Chữ C bong bóng thoại và chữ "cAI Workspace" dùng `currentColor`: đặt màu bằng CSS `color`
 *   (vd. `text-[var(--foreground)]`).
 * - Chấm trong miệng chữ C đọc `var(--blue)` (theme tối tự đổi sang #91b6ff).
 * - `mono` = chấm cùng màu chữ (in một màu, đặt trên ảnh).
 * - Id clipPath riêng cho từng instance (nhiều logo trên một trang không lẫn nhau).
 */
type Props = {
  /** `lockup` = C + cAI Workspace; `mark` = chỉ chữ C; `wordmark` = chỉ chữ cAI Workspace. */
  variant?: 'lockup' | 'mark' | 'wordmark';
  /** Chiều cao; chiều rộng tự tính theo tỉ lệ. */
  height?: number | string;
  className?: string;
  /** Tên đọc được; `null` = chỉ để trang trí (aria-hidden), khi bên cạnh đã có tên. */
  title?: string | null;
  mono?: boolean;
};

const RING = 'M78.75 23.72A37 37 0 1 0 78.75 70.28L65.15 59.27A19.5 19.5 0 1 1 65.15 34.73Z';
const TAIL = 'M22.49 66.98L20.07 68.75Q22.71 72.39 15 89.5Q30.84 78.97 34.95 80.8L36.17 78.06Z';

export function CaiWorkspaceLogo({ variant = 'lockup', height = 40, className, title, mono = false }: Props) {
  // useId của React có ký tự không hợp lệ trong `url(#…)`: chỉ giữ chữ, số, gạch.
  const band = `cai${useId().replace(/[^a-zA-Z0-9_-]/g, '')}-band`;
  const label = title === undefined ? (variant === 'mark' ? 'cAI' : 'cAI Workspace') : title;
  const a11y = label === null
    ? { 'aria-hidden': true as const, focusable: 'false' as const }
    : { role: 'img', 'aria-label': label };
  const viewBox = variant === 'mark' ? '6 6 88 88' : variant === 'wordmark' ? '98 26 306 54' : '0 0 404 100';

  return (
    <svg viewBox={viewBox} height={height} className={className} xmlns="http://www.w3.org/2000/svg" {...a11y}>
      {label && <title>{label}</title>}
      <defs>
        {/* W, k, A, I cắt bằng đầu nét theo dải chữ hoa */}
        <clipPath id={band}>
          <rect x="0" y="34" width="4000" height="32" />
        </clipPath>
      </defs>
      {variant !== 'wordmark' && (
        <g>
          <path d={RING} fill="currentColor" />
          <path d={TAIL} fill="currentColor" />
          <circle cx="78.25" cy="47" r="8.5" style={{ fill: mono ? 'currentColor' : 'var(--blue, #2563eb)' }} />
        </g>
      )}
      {variant !== 'mark' && (
        <g>
          <g fill="none" strokeWidth="4.6" strokeLinecap="butt" strokeLinejoin="miter" strokeMiterlimit="20" stroke="currentColor">
          <path d="M119.21,47.51A9.7,9.7 0 1,0 119.21,60.49" />
          </g>
          <g fill="none" strokeWidth="4.6" strokeLinecap="butt" strokeLinejoin="miter" strokeMiterlimit="20" stroke="currentColor">
          <path d="M129.84,57.5H142.17" />
          <path d="M153.2,34V66" />
          <g clipPath={`url(#${band})`}>
          <path d="M126.8,72L136,28L145.2,72" />
          </g>
          </g>
          <g fill="none" strokeWidth="4.6" strokeLinecap="butt" strokeLinejoin="miter" strokeMiterlimit="20" stroke="currentColor">
          <path d="M205.7 54a9.7 9.7 0 1 0 19.4 0a9.7 9.7 0 1 0 -19.4 0" />
          <path d="M233.8 66V53.51A9.21 9.21 0 0 1 243.01 44.3h1.2" />
          <path d="M280.3 46.82C278.95 44.88 277.29 44.3 275.42 44.3C272.3 44.3 270.42 46.63 270.42 49.54C270.42 53.03 272.81 53.61 275.42 54.39C278.33 55.16 280.41 56.13 280.41 59.04C280.41 61.76 278.33 63.7 275.42 63.7C273.23 63.7 271.26 62.54 270.32 60.21" />
          <path d="M289.82 54a9.7 9.7 0 1 0 19.4 0a9.7 9.7 0 1 0 -19.4 0" />
          <path d="M289.82 42V75" />
          <path d="M318.42 54a9.7 9.7 0 1 0 19.4 0a9.7 9.7 0 1 0 -19.4 0" />
          <path d="M337.82 42V66" />
          <path d="M373.62 54H393.02A9.7 9.7 0 1 0 390.52 60.49" />
          <g clipPath={`url(#${band})`}>
          <path d="M169.6 28L178.8 72L186.8 39L194.8 72L204 28" />
          <path d="M250.11 34V66" />
          <path d="M266.81 39L250.11 57.5" />
          <path d="M253.31 52.5L265.81 69" />
          </g>
          </g>
          <g fill="none" strokeWidth="4.6" strokeLinecap="butt" strokeLinejoin="miter" strokeMiterlimit="20">
          <path d="M363.92,47.51A9.7,9.7 0 1,0 363.92,60.49" stroke="currentColor" />
          </g>
        </g>
      )}
    </svg>
  );
}
