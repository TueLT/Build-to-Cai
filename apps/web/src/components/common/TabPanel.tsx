import React, { createContext, useContext, useState } from 'react';

/** Panel đang hiện hay đang ẩn (`hidden`). Nội dung đọc lại theo SSE dùng `useTabPanelActive` + `useVisibleRevision`
 * (lib/pageVisibility.ts) để panel ẩn không tự đọc lại; mở lại thì đọc bù một lần. Ngoài TabPanel luôn là `true`. */
const TabPanelActiveContext = createContext(true);
export const useTabPanelActive = () => useContext(TabPanelActiveContext);

interface TabPanelProps {
  active: boolean;
  label?: string;
  className?: string;
  children: React.ReactNode;
}

/**
 * Panel của một tab: chỉ mount khi được mở lần đầu, sau đó giữ nguyên (ẩn bằng `hidden`) khi đổi tab.
 * Nhờ vậy quay lại tab cũ không unmount/tải lại API (không nháy "đang tải" và nhảy chiều cao), bộ lọc
 * và vị trí "Tải thêm" vẫn còn; `.tab-panel` chạy fade mỗi lần panel hiện lại.
 */
export const TabPanel: React.FC<TabPanelProps> = ({ active, label, className = '', children }) => {
  const [visited, setVisited] = useState(active);
  if (active && !visited) setVisited(true);
  if (!visited) return null;
  return (
    <div role="tabpanel" aria-label={label} hidden={!active} className={`tab-panel ${className}`}>
      <TabPanelActiveContext.Provider value={active}>{children}</TabPanelActiveContext.Provider>
    </div>
  );
};
