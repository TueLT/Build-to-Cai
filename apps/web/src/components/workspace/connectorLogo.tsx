import type React from 'react';
import { Braces, Database, LayoutGrid } from 'lucide';
import { MorphIcon } from '../common/MorphIcon';
import {
  GmailLogo, GoogleCalendarLogo, GoogleDocsLogo, GoogleDriveLogo, GoogleFormsLogo, GoogleLogo, GoogleSheetsLogo, GoogleSlidesLogo,
} from '../common/GoogleLogo';
import { FacebookLogo, InstagramLogo, MetaLogo } from '../common/MetaLogo';

// Danh mục connector không khai logo: nhận theo id hoặc tên — Google Drive dùng logo Drive, connector Google khác dùng
// logo "G"; quảng cáo Meta dùng dấu vô cực Meta, Page Facebook dùng logo Facebook, Instagram dùng logo Instagram;
// connector PostgreSQL (nhận cả theo mô tả vì tên thường không nêu DB) dùng logo PostgreSQL; còn lại là chữ cái đầu của
// tên, màu cố định theo tên để các connector phân biệt được.
const LETTER_COLORS = ['text-[var(--chart-1)]', 'text-[var(--green)]', 'text-[var(--amber)]', 'text-[var(--purple)]', 'text-[var(--red)]'];
const matches = (pattern: RegExp, ...texts: (string | undefined)[]) => texts.some((text) => pattern.test(text ?? ''));

/** Logo Meta theo id/tên: quảng cáo Meta → dấu vô cực, Page/Facebook → Facebook, Instagram → Instagram; null = không phải Meta. */
function metaLogo(...texts: (string | undefined)[]): ((props: { size?: number }) => React.ReactElement) | null {
  if (matches(/meta[-_ ]?ads|quảng cáo meta/i, ...texts)) return MetaLogo;
  if (matches(/facebook|meta[-_ ]?pages?/i, ...texts)) return FacebookLogo;
  if (matches(/instagram/i, ...texts)) return InstagramLogo;
  return null;
}

/** Connector là PostgreSQL? Nhận theo id, tên hoặc mô tả trong danh mục (tên thường không nêu DB, vd. `fleet-db`). */
export function isPostgresConnector(item: { id?: string; name?: string; description?: string | null }): boolean {
  return matches(/postgres/i, item.id, item.name, item.description ?? undefined);
}

/** Ô logo của một mục danh mục connector (thẻ ở trang Kết nối và danh mục Template). */
export function ConnectorTile({ id, name, description, large = false }: {
  id?: string; name: string; description?: string; large?: boolean;
}) {
  const box = `grid flex-none place-items-center rounded-xl border border-[var(--border)] bg-[var(--background)] ${large ? 'h-14 w-14' : 'h-12 w-12'}`;
  if (isPostgresConnector({ id, name, description })) {
    return <span className={box}><img src="/logo-postgresql.svg" alt="" width={large ? 30 : 26} height={large ? 30 : 26} /></span>;
  }
  if (matches(/drive/i, id, name)) return <span className={box}><GoogleDriveLogo size={large ? 30 : 26} /></span>;
  if (matches(/google/i, id, name)) return <span className={box}><GoogleLogo size={large ? 28 : 24} /></span>;
  const Meta = metaLogo(id, name);
  if (Meta) return <span className={box}><Meta size={large ? 30 : 26} /></span>;
  const color = LETTER_COLORS[[...name].reduce((sum, char) => sum + char.charCodeAt(0), 0) % LETTER_COLORS.length];
  return <span className={`${box} font-semibold ${color} ${large ? 'text-xl' : 'text-lg'}`}>{name.trim().charAt(0).toUpperCase()}</span>;
}

// Logo theo namespace dịch vụ Google; dịch vụ chưa có logo riêng dùng logo "G".
const GOOGLE_PRODUCT_LOGO: Record<string, (props: { size?: number }) => React.ReactElement> = {
  drive: GoogleDriveLogo, sheets: GoogleSheetsLogo, docs: GoogleDocsLogo, slides: GoogleSlidesLogo, forms: GoogleFormsLogo,
  calendar: GoogleCalendarLogo, gmail: GmailLogo,
};

/**
 * Logo nhỏ ở đầu cột ma trận. `product`: namespace dịch vụ Google (logo riêng hoặc "G"); `postgres`: connector PostgreSQL
 * (logo PostgreSQL); connector Meta theo tên (Facebook, Instagram, quảng cáo Meta); còn lại là connector khác, dùng icon
 * theo loại (DB, API, mặc định lưới).
 */
export function ConnectorLogo({ product, name, postgres = false, size = 18 }: { product?: string; name: string; postgres?: boolean; size?: number }) {
  if (postgres) return <img src="/logo-postgresql.svg" alt="" width={size} height={size} />;
  if (product) {
    const Logo = GOOGLE_PRODUCT_LOGO[product] ?? GoogleLogo;
    return <Logo size={Logo === GoogleLogo ? size - 2 : size} />;
  }
  const Meta = metaLogo(name);
  if (Meta) return <Meta size={size} />;
  const icon = matches(/db|sql|postgres|database/i, name) ? Database : matches(/api|http|rest/i, name) ? Braces : LayoutGrid;
  return <MorphIcon icon={icon} size={size} className="text-[var(--muted-foreground)]" />;
}
