import { useId } from 'react';

/** Logo Facebook (vòng tròn xanh, chữ "f" khoét; inline, không tải ngoài). Không có `size` thì kích thước do CSS đặt. */
export function FacebookLogo({ size }: { size?: number }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} aria-hidden="true" focusable="false">
      <path fill="#0866FF" d="M9.101 23.691v-7.98H6.627v-3.667h2.474v-1.58c0-4.085 1.848-5.978 5.858-5.978.401 0 .955.042 1.468.103a8.68 8.68 0 0 1 1.141.195v3.325a8.623 8.623 0 0 0-.653-.036 26.805 26.805 0 0 0-.733-.009c-.707 0-1.259.096-1.675.309a1.686 1.686 0 0 0-.679.622c-.258.42-.374.995-.374 1.752v1.297h3.919l-.386 2.103-.287 1.564h-3.246v8.245C19.396 23.238 24 18.179 24 12.044c0-6.627-5.373-12-12-12s-12 5.373-12 12c0 5.628 3.874 10.35 9.101 11.647Z" />
    </svg>
  );
}

/** Logo Instagram (ô vuông gradient, máy ảnh trắng). Mỗi bản có id gradient riêng để nhiều logo cùng trang không đè nhau. */
export function InstagramLogo({ size }: { size?: number }) {
  const gradient = `ig-${useId().replace(/:/g, '')}`;
  return (
    <svg viewBox="0 0 48 48" width={size} height={size} aria-hidden="true" focusable="false">
      <defs>
        <radialGradient id={gradient} cx="0.3" cy="1.07" r="1.25">
          <stop offset="0" stopColor="#FFDD55" />
          <stop offset="0.45" stopColor="#FF543E" />
          <stop offset="1" stopColor="#C837AB" />
        </radialGradient>
      </defs>
      <rect width="48" height="48" rx="12" fill={`url(#${gradient})`} />
      <rect x="11" y="11" width="26" height="26" rx="8" fill="none" stroke="#fff" strokeWidth="3" />
      <circle cx="24" cy="24" r="6.5" fill="none" stroke="#fff" strokeWidth="3" />
      <circle cx="31.6" cy="16.4" r="1.9" fill="#fff" />
    </svg>
  );
}

/** Dấu vô cực màu xanh Meta (connector quảng cáo Meta). */
export function MetaLogo({ size }: { size?: number }) {
  return (
    <svg viewBox="0 0 48 48" width={size} height={size} aria-hidden="true" focusable="false">
      <path fill="none" stroke="#0866FF" strokeWidth="5" strokeLinecap="round" strokeLinejoin="round"
        d="M24 24C20 18 15 15 11 15 6.5 15 4 19 4 24s2.5 9 7 9c4 0 9-3 13-9s9-9 13-9c4.5 0 7 4 7 9s-2.5 9-7 9c-4 0-9-3-13-9Z" />
    </svg>
  );
}
