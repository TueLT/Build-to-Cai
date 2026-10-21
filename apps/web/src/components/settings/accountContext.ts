import { createContext, useContext } from 'react';
import type { AuthMethod, OrgMembership } from '../../api/client';
import type { Persona } from '../../types/cai-workspace';

/**
 * Người đang dùng workspace (Spec 140 §4): Hồ sơ trong Cài đặt, bảng lệnh và menu Trợ giúp đọc từ đây thay vì truyền prop
 * qua từng lớp. Chỉ để hiển thị; quyền vẫn do backend kiểm.
 */
export interface Account {
  devUser: string;
  persona: Persona;
  authMethod: AuthMethod;
  /** Email Google của phiên Google; null với người mẫu. */
  googleEmail: string | null;
  orgs: OrgMembership[];
  onLogout: () => void;
}

export const AccountContext = createContext<Account | null>(null);
export const useAccount = () => useContext(AccountContext);
