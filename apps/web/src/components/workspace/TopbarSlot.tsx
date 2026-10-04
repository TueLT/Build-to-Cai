import React from 'react';
import { createPortal } from 'react-dom';

/**
 * Chỗ trống bên phải tiêu đề của thanh trên cùng (phản hồi #16/#18): màn đang mở (phòng) đặt thanh của nó vào đây để chỉ
 * còn một hàng đầu trang — tên phòng ở tiêu đề, nhóm ảnh thành viên và "Việc đang chạy" ngay cạnh. Không có thanh trên
 * cùng (test, trang nhúng) thì nơi dùng tự vẽ tại chỗ.
 */
export const TopbarSlotContext = React.createContext<HTMLElement | null>(null);

/** Vẽ `children` vào chỗ trống của thanh trên cùng; không có chỗ trống thì trả `fallback`. */
export function TopbarPortal({ children, fallback }: { children: React.ReactNode; fallback: React.ReactNode }) {
  const slot = React.useContext(TopbarSlotContext);
  return slot ? createPortal(children, slot) : <>{fallback}</>;
}
