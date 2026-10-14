/**
 * Bấm agent trong màn hội thoại (avatar/tên người nói, @nhắc agent, danh sách agent của phòng) mở hồ sơ agent ở khung
 * bên phải — cùng hồ sơ với sơ đồ agent ở Workspace. Màn hội thoại cấp hàm mở qua context; ngoài màn đó (không có
 * provider) avatar/tên/@nhắc giữ nguyên dạng chữ, không bấm được.
 */
import React from 'react';

const OpenAgentProfileContext = React.createContext<((agentId: string) => void) | null>(null);

export function OpenAgentProfileProvider({ onOpen, children }: {
  onOpen: (agentId: string) => void;
  children: React.ReactNode;
}) {
  return <OpenAgentProfileContext.Provider value={onOpen}>{children}</OpenAgentProfileContext.Provider>;
}

/** Hàm mở hồ sơ agent của màn hội thoại; null khi không có provider. */
export function useOpenAgentProfile(): ((agentId: string) => void) | null {
  return React.useContext(OpenAgentProfileContext);
}
