import type React from 'react';

/** Logo "G" 4 màu chính thức của Google (inline, không tải ngoài). Không có `size` thì kích thước do CSS đặt. */
export function GoogleLogo({ size }: { size?: number }) {
  return (
    <svg viewBox="0 0 48 48" width={size} height={size} aria-hidden="true" focusable="false">
      <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
      <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
      <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
      <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
      <path fill="none" d="M0 0h48v48H0z" />
    </svg>
  );
}

/** Logo tam giác chính thức của Google Drive (inline, không tải ngoài). */
export function GoogleDriveLogo({ size }: { size?: number }) {
  return (
    <svg viewBox="0 0 87.3 78" width={size} height={size} aria-hidden="true" focusable="false">
      <path fill="#0066DA" d="m6.6 66.85 3.85 6.65c.8 1.4 1.95 2.5 3.3 3.3l13.75-23.8h-27.5c0 1.55.4 3.1 1.2 4.5z" />
      <path fill="#00AC47" d="m43.65 25-13.75-23.8c-1.35.8-2.5 1.9-3.3 3.3l-25.4 44a9.06 9.06 0 0 0 -1.2 4.5h27.5z" />
      <path fill="#EA4335" d="m73.55 76.8c1.35-.8 2.5-1.9 3.3-3.3l1.6-2.75 7.65-13.25c.8-1.4 1.2-2.95 1.2-4.5h-27.502l5.852 11.5z" />
      <path fill="#00832D" d="m43.65 25 13.75-23.8c-1.35-.8-2.9-1.2-4.5-1.2h-18.5c-1.6 0-3.15.45-4.5 1.2z" />
      <path fill="#2684FC" d="m59.8 53h-32.3l-13.75 23.8c1.35.8 2.9 1.2 4.5 1.2h50.8c1.6 0 3.15-.45 4.5-1.2z" />
      <path fill="#FFBA00" d="m73.4 26.5-12.7-22c-.8-1.4-1.95-2.5-3.3-3.3l-13.75 23.8 16.15 28h27.45c0-1.55-.4-3.1-1.2-4.5z" />
    </svg>
  );
}

/** Trang giấy góc gấp chung của logo Docs/Sheets/Slides/Forms rút gọn; `children` là hình trắng trên trang. */
function GoogleFileLogo({ size, color, fold, children }: { size?: number; color: string; fold: string; children: React.ReactNode }) {
  return (
    <svg viewBox="0 0 48 64" width={size ? (size * 48) / 64 : undefined} height={size} aria-hidden="true" focusable="false">
      <path fill={color} d="M30 0H4.5A4.5 4.5 0 0 0 0 4.5v55A4.5 4.5 0 0 0 4.5 64h39a4.5 4.5 0 0 0 4.5-4.5V18z" />
      <path fill={fold} d="M30 0v13.5a4.5 4.5 0 0 0 4.5 4.5H48z" />
      {children}
    </svg>
  );
}

/** Logo Google Sheets rút gọn: trang xanh lá, lưới bảng trắng (inline, không tải ngoài). */
export function GoogleSheetsLogo({ size }: { size?: number }) {
  return (
    <GoogleFileLogo size={size} color="#0F9D58" fold="#87CEAC">
      <path fill="#FFFFFF" d="M11 30h26v21H11z" />
      <path fill="#0F9D58" d="M22.5 30h3v21h-3zM11 36.5h26v2.5H11zm0 6.5h26v2.5H11z" />
    </GoogleFileLogo>
  );
}

/** Logo Google Docs rút gọn: trang xanh dương, các dòng chữ trắng. */
export function GoogleDocsLogo({ size }: { size?: number }) {
  return (
    <GoogleFileLogo size={size} color="#4285F4" fold="#A1C2FA">
      <path fill="#FFFFFF" d="M11 30h26v3H11zm0 7h26v3H11zm0 7h26v3H11zm0 7h18v3H11z" />
    </GoogleFileLogo>
  );
}

/** Logo Google Slides rút gọn: trang vàng, khung trình chiếu trắng. */
export function GoogleSlidesLogo({ size }: { size?: number }) {
  return (
    <GoogleFileLogo size={size} color="#F4B400" fold="#FADA80">
      <path fill="#FFFFFF" fillRule="evenodd" d="M11 30h26v20H11zm3.5 3.5v13h19v-13z" />
    </GoogleFileLogo>
  );
}

/** Logo Google Forms rút gọn: trang tím, danh sách câu hỏi (chấm + dòng). */
export function GoogleFormsLogo({ size }: { size?: number }) {
  return (
    <GoogleFileLogo size={size} color="#7248B9" fold="#B9A4DC">
      <path fill="#FFFFFF" d="M11 31h4v4h-4zm7 0.5h19v3H18zM11 39h4v4h-4zm7 0.5h19v3H18zM11 47h4v4h-4zm7 0.5h19v3H18z" />
    </GoogleFileLogo>
  );
}

/** Logo Google Calendar rút gọn: ô lịch viền bốn màu Google, số 31 ở giữa (inline, không tải ngoài). */
export function GoogleCalendarLogo({ size }: { size?: number }) {
  return (
    <svg viewBox="0 0 48 48" width={size} height={size} aria-hidden="true" focusable="false">
      <path fill="#FFFFFF" d="M37 11H11v26h26z" />
      <path fill="#EA4335" d="M37 48l11-11h-11z" />
      <path fill="#FBBC04" d="M48 11H37v26h11z" />
      <path fill="#34A853" d="M37 37H11v11h26z" />
      <path fill="#188038" d="M0 37v7a4 4 0 0 0 4 4h7V37z" />
      <path fill="#1967D2" d="M48 11V4a4 4 0 0 0-4-4h-7v11z" />
      <path fill="#4285F4" d="M37 0H4a4 4 0 0 0-4 4v33h11V11h26z" />
      <text x="24" y="31.5" textAnchor="middle" fontFamily="Arial, sans-serif" fontWeight="700" fontSize="15" fill="#4285F4">31</text>
    </svg>
  );
}

/** Logo Gmail chính thức (chữ M phong bì bốn màu; inline, không tải ngoài). */
export function GmailLogo({ size }: { size?: number }) {
  return (
    <svg viewBox="0 0 48 36" width={size} height={size ? (size * 36) / 48 : undefined} aria-hidden="true" focusable="false">
      <path fill="#4285F4" d="M3.27 36h7.64V17.45L0 9.27v23.46A3.27 3.27 0 0 0 3.27 36z" />
      <path fill="#34A853" d="M37.09 36h7.64A3.27 3.27 0 0 0 48 32.73V9.27l-10.91 8.18z" />
      <path fill="#FBBC04" d="M37.09 3.27v14.18L48 9.27V4.91c0-4.05-4.62-6.36-7.85-3.93z" />
      <path fill="#EA4335" d="M10.91 17.45V3.27L24 13.09l13.09-9.82v14.18L24 27.27z" />
      <path fill="#C5221F" d="M0 4.91v4.36l10.91 8.18V3.27L7.85.98C4.61-1.45 0 .86 0 4.91z" />
    </svg>
  );
}

/** Logo Google Ads rút gọn: chữ "A" thanh vàng và thanh xanh dương, chấm xanh lá ở chân trái (inline, không tải ngoài). */
export function GoogleAdsLogo({ size }: { size?: number }) {
  return (
    <svg viewBox="0 0 48 48" width={size} height={size} aria-hidden="true" focusable="false">
      <path stroke="#FBBC04" strokeWidth="11" strokeLinecap="round" fill="none" d="M24 10 13 31" />
      <path stroke="#4285F4" strokeWidth="11" strokeLinecap="round" fill="none" d="M24 10l13 25" />
      <circle fill="#34A853" cx="11" cy="36" r="6.5" />
    </svg>
  );
}

/** Logo Google Analytics rút gọn: ba cột cam tăng dần (chấm, cột vừa, cột cao). */
export function GoogleAnalyticsLogo({ size }: { size?: number }) {
  return (
    <svg viewBox="0 0 48 48" width={size} height={size} aria-hidden="true" focusable="false">
      <rect fill="#F9AB00" x="32" y="4" width="12" height="40" rx="6" />
      <rect fill="#E37400" x="18" y="18" width="12" height="26" rx="6" />
      <circle fill="#E37400" cx="10" cy="38" r="6" />
    </svg>
  );
}

/** Logo YouTube: ô đỏ bo góc, tam giác phát trắng (inline, không tải ngoài). */
export function YouTubeLogo({ size }: { size?: number }) {
  return (
    <svg viewBox="0 0 48 34" width={size} height={size ? (size * 34) / 48 : undefined} aria-hidden="true" focusable="false">
      <path fill="#FF0000" d="M47 5.3A6 6 0 0 0 42.8 1C39 0 24 0 24 0S9 0 5.2 1A6 6 0 0 0 1 5.3C0 9 0 17 0 17s0 8 1 11.7A6 6 0 0 0 5.2 33C9 34 24 34 24 34s15 0 18.8-1a6 6 0 0 0 4.2-4.3C48 25 48 17 48 17s0-8-1-11.7z" />
      <path fill="#FFFFFF" d="M19.2 24.3 31.7 17 19.2 9.7z" />
    </svg>
  );
}

/** Logo Google Search Console rút gọn: cửa sổ trình duyệt xám, kính lúp xanh dương. */
export function SearchConsoleLogo({ size }: { size?: number }) {
  return (
    <svg viewBox="0 0 48 48" width={size} height={size} aria-hidden="true" focusable="false">
      <rect fill="#E8EAED" x="3" y="5" width="42" height="32" rx="4" />
      <path fill="#5F6368" d="M7 5h34a4 4 0 0 1 4 4v4H3V9a4 4 0 0 1 4-4z" />
      <circle stroke="#4285F4" strokeWidth="4" fill="none" cx="23" cy="25" r="7" />
      <path stroke="#4285F4" strokeWidth="5" strokeLinecap="round" fill="none" d="m29 31 9 9" />
    </svg>
  );
}
