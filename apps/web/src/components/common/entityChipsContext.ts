/**
 * Chip thực thể trong chữ của agent (Spec 082) và link `cai:` (Spec 083): `Markdown` đọc context này để biết token nào là
 * thực thể và vẽ chip thế nào. Nơi cấp (App, màn hội thoại) quyết định từ điển và hành động khi bấm; không có provider thì
 * markdown hiện chữ như cũ và link `cai:` chỉ còn nhãn.
 */
import React from 'react';
import type { EntityToken } from './entityTokens';

export interface EntityChips {
  tokens: readonly EntityToken[];
  /** `T-<số>` thành chip ticket. */
  tickets: boolean;
  /** Vẽ một lần nhắc (`ref` từ token, `text` đúng như trong chữ). */
  render: (ref: string, text: string) => React.ReactNode;
  /** Vẽ link `cai:` (đích không hợp lệ → nhãn thường). */
  renderLink: (href: string, label: React.ReactNode) => React.ReactNode;
}

export const EntityChipsContext = React.createContext<EntityChips | null>(null);

export const useEntityChips = () => React.useContext(EntityChipsContext);
