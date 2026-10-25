import { forwardRef, useCallback, useImperativeHandle, useState } from 'react';
import type { FileSearchHit, MessageSearchHit } from '../../api/client';
import { CommandPalette, type PaletteItem } from './CommandPalette';
import { FeedbackDialog } from './FeedbackDialog';
import { ShortcutsDialog } from './ShortcutsDialog';

export type WorkspaceDialog = 'palette' | 'shortcuts' | 'feedback';

export interface WorkspaceDialogsHandle {
  open: (dialog: WorkspaceDialog) => void;
  /** Đang mở đúng hộp này thì đóng, không thì mở (Ctrl/⌘ K). */
  toggle: (dialog: WorkspaceDialog) => void;
}

interface WorkspaceDialogsProps {
  devUser: string;
  palette: { items: PaletteItem[]; suggested: PaletteItem[] };
  onOpenMessage: (hit: MessageSearchHit) => void;
  onOpenFile: (hit: FileSearchHit) => void;
}

/**
 * Bảng lệnh, phím tắt và góp ý (Spec 140 §3, §7): mỗi lúc một hộp. Trạng thái mở nằm ở đây, không ở khung app, để
 * Ctrl/⌘ K hay Esc chỉ vẽ lại hộp thoại thay vì cả app (INP, Spec 140 D16).
 */
export const WorkspaceDialogs = forwardRef<WorkspaceDialogsHandle, WorkspaceDialogsProps>(function WorkspaceDialogs(
  { devUser, palette, onOpenMessage, onOpenFile }, ref,
) {
  const [openDialog, setOpenDialog] = useState<WorkspaceDialog | null>(null);
  useImperativeHandle(ref, () => ({
    open: (dialog) => setOpenDialog(dialog),
    toggle: (dialog) => setOpenDialog((current) => (current === dialog ? null : dialog)),
  }), []);
  const close = useCallback(() => setOpenDialog(null), []);
  return (
    <>
      <CommandPalette open={openDialog === 'palette'} onClose={close} devUser={devUser} items={palette.items}
        suggested={palette.suggested} onOpenMessage={onOpenMessage} onOpenFile={onOpenFile} />
      <ShortcutsDialog open={openDialog === 'shortcuts'} onClose={close} />
      <FeedbackDialog open={openDialog === 'feedback'} onClose={close} devUser={devUser} />
    </>
  );
});
