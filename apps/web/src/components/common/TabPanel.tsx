import React, { useState } from 'react';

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
      {children}
    </div>
  );
};
