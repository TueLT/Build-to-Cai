import React, { forwardRef, useEffect, useImperativeHandle, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ArrowUp, AtSign, FolderOpen, ListEnd, Paperclip, Square, SquareSlash } from 'lucide';
import type { ConversationFileView, RoomMemberView } from '../../api/client';
import type { AgentOption } from '../../api/useDirectory';
import { UPLOAD_ACCEPT, type ComposerAttachment } from '../../api/useConversation';
import { useTypingPeers, useTypingReporter } from '../../api/useTyping';
import { ChatComposer } from '../common/ChatComposer';
import { MorphIcon } from '../common/MorphIcon';
import { ApprovalModeChip } from './ApprovalModeChip';
import { ComputerDeviceChip } from './computer/ComputerDeviceChip';
import { ComposerAttachmentChips, ConversationFilesPanel, useFileDrop } from './FileAttachments';
import { useRefDisplay } from './identityDisplay';
import { useMentionPicker } from './MentionPicker';
import { HashTaskMenu, type OwnTask } from './PinnedTasks';
import { useSkillSlashMenu, type LoadSkills } from './SkillSlashMenu';
import { TypingIndicator } from './TypingIndicator';

/** Điều khiển khung soạn từ màn hội thoại: focus ô nhập, đặt/sửa chữ (thẻ gợi ý, chọn việc "#n"). */
export interface ConversationComposerHandle {
  focus: () => void;
  setText: (update: string | ((current: string) => string)) => void;
}

interface ConversationComposerProps {
  conversationId: string | null;
  viewerId: string;
  isRoom: boolean;
  /** Agent đích (menu "/" đọc skill của agent này). */
  targetAgentId: string;
  loadSkills?: LoadSkills;
  /** Menu "@": agent nhắc được (agent chính đứng đầu) và thành viên phòng (trừ chính mình). */
  mentionAgents: AgentOption[];
  mentionMembers?: RoomMemberView[];
  leadAgentId?: string;
  attachments: ComposerAttachment[];
  onAttachFiles?: (files: File[]) => void;
  onRemoveAttachment?: (localId: string) => void;
  onAttachExisting?: (file: ConversationFileView) => void;
  /** Dòng trạng thái trong khung soạn (đang trả lời câu hỏi, tranh luận, chờ quyền…) — màn hội thoại dựng sẵn. */
  header?: React.ReactNode;
  /** Việc "#n" của viewer còn chạy: gõ đúng "#" thì hiện menu chọn việc. */
  hashTasks: OwnTask[];
  ariaLabel: string;
  placeholder: string;
  placeholderHints?: string[];
  /** Mục "Chọn skill" của menu "+" (không có khi khung soạn đang là câu trả lời/chỉ dẫn). */
  allowSlash: boolean;
  /** Không gửi được lúc này (đang gửi, đang chờ trả lời, đang tải file, đang tạm dừng). */
  sendBlocked: boolean;
  sending: boolean;
  sendLabel: string;
  /** Gửi chữ đã gõ (kèm ref được @); trả `true` khi đã gửi — khung soạn xóa chữ. `queue` = người chọn xếp thành việc
   * mới (Alt+Enter hoặc nút xếp hàng, chỉ khi có `queueLabel`). */
  onSend: (text: string, mentions: string[], queue?: boolean) => boolean;
  /** Spec 049: Enter đang là chỉ dẫn cho việc đang chạy — có nhãn thì Alt+Enter và nút cạnh nút gửi xếp chữ thành việc
   * mới sau việc đó. */
  queueLabel?: string;
  /** Có menu/panel nào của khung soạn đang mở (menu "+", panel file, menu "/" hoặc "@") — Esc khi đó không tạm dừng việc. */
  onOverlayChange?: (open: boolean) => void;
  /** Đúng một việc của viewer đang chạy: ô nhập trống thì nút gửi thành nút Dừng (như Esc). */
  onStop?: () => void;
  /** Đã bấm Dừng, agent đang làm xong bước dở (nút Dừng khóa). */
  stopping?: boolean;
}

/** Ảnh chụp màn hình dán vào có tên chung ("image.png"): đặt tên theo giờ dán để các ảnh trong hội thoại phân biệt được. */
function namePastedFile(file: File): File {
  const match = /^image\.(png|jpe?g)$/i.exec(file.name);
  if (!match) return file;
  const stamp = new Date().toISOString().slice(0, 19).replace(/[-:]/g, '').replace('T', '-');
  return new File([file], `pasted-${stamp}.${match[1].toLowerCase()}`, { type: file.type, lastModified: file.lastModified });
}

/**
 * Khung soạn tin của màn hội thoại: ô nhập, menu "+" (đính kèm, file của hội thoại, "@", "/"), menu "@"/"/"/"#n",
 * kéo thả file, chip file đang soạn, chỉ báo "đang nhập" (phòng), nút gửi.
 *
 * Chữ đang gõ là state của riêng khung soạn: gõ phím chỉ render lại khung soạn, không render lại màn hội thoại (luồng tin,
 * khối hoạt động, thẻ kế hoạch). Màn hội thoại dựng sẵn những gì phụ thuộc trạng thái hội thoại (dòng trạng thái, nhãn,
 * có cho gửi không) và quyết định gửi vào đâu (`onSend`).
 */
export const ConversationComposer = forwardRef<ConversationComposerHandle, ConversationComposerProps>(function ConversationComposer({
  conversationId, viewerId, isRoom, targetAgentId, loadSkills, mentionAgents, mentionMembers, leadAgentId,
  attachments, onAttachFiles, onRemoveAttachment, onAttachExisting, header, hashTasks, ariaLabel, placeholder,
  placeholderHints, allowSlash, sendBlocked, sending, sendLabel, onSend, queueLabel, onOverlayChange, onStop,
  stopping = false,
}, ref) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const [inputValue, setInputValue] = useState('');
  const [menuOpen, setMenuOpen] = useState(false);
  const [filesPanelOpen, setFilesPanelOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const menuButtonRef = useRef<HTMLButtonElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const canAttach = !!onAttachFiles;
  const drop = useFileDrop((files) => onAttachFiles?.(files), canAttach);
  // Spec 060: chỉ phòng có nhiều người mới cần chỉ báo "đang nhập"; hội thoại riêng chỉ có một người.
  const typingPeers = useTypingPeers(conversationId, viewerId, isRoom);
  const typingReporter = useTypingReporter(conversationId, viewerId, isRoom);
  /** Spec 140 D19 (CV-2): dán ảnh/tệp vào ô nhập = đính kèm; dán chữ vẫn vào ô nhập như thường. */
  const onPaste = (event: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const files = Array.from(event.clipboardData?.files ?? []);
    if (!canAttach || files.length === 0) return;
    event.preventDefault();
    onAttachFiles?.(files.map(namePastedFile));
  };

  useImperativeHandle(ref, () => ({
    focus: () => inputRef.current?.focus(),
    setText: (update) => setInputValue(update),
  }), []);

  const slash = useSkillSlashMenu({ value: inputValue, setValue: setInputValue, agentId: targetAgentId, loadSkills });
  // Spec 055 §4: menu "@" (nhắc agent → giao thẳng); khi mở thì nhận phím thay menu "/".
  const mention = useMentionPicker({ value: inputValue, setValue: setInputValue, agents: mentionAgents,
    members: mentionMembers, leadAgentId });
  const picker = mention.open ? mention : slash;

  const overlayOpen = menuOpen || filesPanelOpen || slash.open || mention.open;
  useEffect(() => { onOverlayChange?.(overlayOpen); }, [overlayOpen, onOverlayChange]);

  // Menu "+" đóng khi bấm ra ngoài hoặc nhấn Esc (Esc trả focus về nút "+").
  useEffect(() => {
    if (!menuOpen) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!menuRef.current?.contains(event.target as Node)) setMenuOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      setMenuOpen(false);
      menuButtonRef.current?.focus();
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [menuOpen]);

  const send = (queue: boolean) => {
    const value = inputValue.trim();
    if (!value || sendBlocked) return;
    if (!onSend(value, mention.mentionsFor(value), queue)) return;
    setInputValue('');
    typingReporter.stopped();
    setMenuOpen(false);
  };
  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    send(false);
  };
  /** Menu "@"/"/" nhận phím trước; Alt+Enter (khi Enter đang là chỉ dẫn) xếp chữ thành việc mới. */
  const onKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    picker.onKeyDown(event);
    if (event.defaultPrevented || !queueLabel || event.key !== 'Enter' || !event.altKey || event.shiftKey
      || event.nativeEvent.isComposing) return;
    event.preventDefault();
    send(true);
  };

  /** Mục "Nhắc agent hoặc người" của menu "+": thêm "@" vào cuối chữ để mở menu nhắc agent/người. */
  const startMention = () => {
    setInputValue((value) => (value && !/\s$/.test(value) ? `${value} @` : `${value}@`));
    inputRef.current?.focus();
  };
  /** Mục "Chọn skill" của menu "+": menu skill chỉ mở khi "/" đứng đầu ô nhập trống. */
  const startSlash = () => {
    setInputValue('/');
    inputRef.current?.focus();
  };
  /** Mục của menu "+" — chỉ những mục dùng được lúc này; không còn mục nào thì không có nút "+". */
  const menuItems: { key: string; label: string; icon: React.ReactNode; run: () => void; disabled?: boolean }[] = [
    ...(canAttach ? [{ key: 'attach', label: t('conversation.attach'), icon: <MorphIcon icon={Paperclip} size={16} />,
      run: () => fileInputRef.current?.click() }] : []),
    ...(canAttach && conversationId ? [{ key: 'files', label: t('files.openPanel'),
      icon: <MorphIcon icon={FolderOpen} size={16} />, run: () => setFilesPanelOpen(true) }] : []),
    ...(mentionAgents.length > 0 ? [{ key: 'mention', label: t('conversation.composerMention'),
      icon: <MorphIcon icon={AtSign} size={16} />, run: startMention }] : []),
    // Menu skill chỉ mở khi "/" đứng đầu ô trống: có chữ rồi thì mục này tắt.
    ...(allowSlash ? [{ key: 'slash', label: t('conversation.composerSlash'),
      icon: <MorphIcon icon={SquareSlash} size={16} />, run: startSlash, disabled: !!inputValue }] : []),
  ];

  return (
    <div
      // Cùng nền với vùng tin nhắn (--background): trước đây dùng --card, ở chế độ tối thành một dải màu riêng dưới luồng tin.
      className={`relative bg-[var(--background)] px-5 pb-3 pt-2 ${drop.dragging ? 'outline-2 outline-dashed outline-[var(--selected)]' : ''}`}
      data-testid="composer-dropzone"
      {...drop.handlers}
    >
      {drop.dragging && (
        <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center bg-[var(--selected-soft)]/70 text-sm font-medium text-[var(--foreground)]">
          {t('files.dropHere')}
        </div>
      )}
      {canAttach && (
        <input ref={fileInputRef} type="file" multiple accept={UPLOAD_ACCEPT} className="hidden"
          data-testid="file-input" aria-label={t('files.choose')}
          onChange={(event) => {
            const files = Array.from(event.target.files ?? []);
            if (files.length) onAttachFiles?.(files);
            event.target.value = '';
          }} />
      )}
      {/* Ô soạn thẳng cột với luồng tin (cột giữa): mép trái ở avatar, mép phải ở mép phải chữ của tin. */}
      <div className="composer-column mx-auto">
      <ComposerAttachmentChips items={attachments} onRemove={(id) => onRemoveAttachment?.(id)} />
      {isRoom && <TypingIndicator names={typingPeers.map((id) => refDisplay(id).label)} />}
      <ChatComposer
        compact
        header={header}
        dictation
        inputRef={inputRef}
        onKeyDown={onKeyDown}
        inputProps={{ ...picker.inputProps, onPaste }}
        popover={inputValue === '#' && hashTasks.length > 0 ? (
          <HashTaskMenu tasks={hashTasks} onPick={(task) => {
            setInputValue(`#${task.number} `);
            inputRef.current?.focus();
          }} />
        ) : picker.menu}
        className="w-full"
        value={inputValue}
        onChange={(value) => { setInputValue(value); typingReporter.typed(value); }}
        onSubmit={submit}
        ariaLabel={ariaLabel}
        placeholder={placeholder}
        // Gợi ý luân phiên chỉ ở chế độ nhập thường; đang trả lời/hướng dẫn thì placeholder theo ngữ cảnh đứng yên.
        placeholderHints={placeholderHints}
        // Một dòng: menu "+" gồm đính kèm, tệp của hội thoại, nhắc agent/người ("@"), chọn skill ("/").
        leading={menuItems.length === 0 ? undefined : (
          <div ref={menuRef} className="relative flex-none">
            <button
              ref={menuButtonRef}
              type="button"
              className="composer-tool text-base font-medium"
              aria-label={t('conversation.composerTools')}
              aria-expanded={menuOpen}
              onClick={() => setMenuOpen((value) => !value)}
            >
              +
            </button>
            {menuOpen && (
              <div role="menu" aria-label={t('conversation.composerTools')}
                className="absolute bottom-10 left-0 z-20 w-64 overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--card)] p-1.5 shadow-lg">
                {menuItems.map((item) => (
                  <button key={item.key} type="button" role="menuitem" data-testid={`composer-${item.key}`}
                    disabled={item.disabled}
                    className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm text-[var(--foreground)] transition hover:bg-[var(--secondary)] disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent"
                    onClick={() => { setMenuOpen(false); item.run(); }}
                  >
                    <span className="flex w-4 flex-none justify-center text-[var(--muted-foreground)]">{item.icon}</span>
                    <span className="flex-1 whitespace-nowrap">{item.label}</span>
                  </button>
                ))}
              </div>
            )}
            {filesPanelOpen && conversationId && (
              <ConversationFilesPanel
                conversationId={conversationId}
                devUser={viewerId}
                attachedIds={attachments.flatMap((item) => (item.fileId ? [item.fileId] : []))}
                onAttach={(file) => onAttachExisting?.(file)}
                onClose={() => setFilesPanelOpen(false)}
              />
            )}
          </div>
        )}
        trailing={
          <>
            {/* Spec 173 §5: máy cloud hay máy của chính người dùng cho trình duyệt của agent (khi đã ghép máy). */}
            <ComputerDeviceChip conversationId={conversationId} devUser={viewerId} />
            {/* Spec 054 §1: chế độ duyệt của người dùng, áp cho yêu cầu kế tiếp. */}
            <ApprovalModeChip />
            {/* Việc của viewer đang chạy và ô nhập trống: nút gửi thành nút Dừng (cùng việc với Esc — tạm dừng sau bước
                đang chạy, phần đã làm được giữ). Gõ chữ thì nút trở lại thành Gửi. */}
            {(onStop || stopping) && !inputValue.trim() ? (
              <button
                type="button"
                onClick={onStop}
                disabled={stopping || !onStop}
                aria-label={stopping ? t('conversation.pause.stopping') : t('conversation.pause.stop')}
                title={stopping ? t('conversation.pause.stopping') : t('conversation.pause.stop')}
                aria-busy={stopping || undefined}
                className="send-btn flex h-7 w-8 flex-none items-center justify-center rounded-md bg-[var(--foreground)] text-[var(--background)] hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-40"
              >
                <MorphIcon icon={Square} size={11} className="fill-current" />
              </button>
            ) : (
              <>
              {queueLabel && inputValue.trim() && (
                <button
                  type="button"
                  onClick={() => send(true)}
                  disabled={sendBlocked}
                  aria-label={queueLabel}
                  title={queueLabel}
                  className="composer-tool flex h-7 w-8 flex-none items-center justify-center rounded-md disabled:cursor-not-allowed disabled:opacity-30"
                >
                  <MorphIcon icon={ListEnd} size={14} />
                </button>
              )}
              <button
                type="submit"
                title={queueLabel ? sendLabel : undefined}
                disabled={!inputValue.trim() || sendBlocked}
                aria-label={sendLabel}
                aria-busy={sending || undefined}
                className="send-btn flex h-7 w-8 flex-none items-center justify-center rounded-md bg-[var(--foreground)] text-[var(--background)] hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-30"
              >
                <MorphIcon icon={ArrowUp} size={14} />
              </button>
              </>
            )}
          </>
        }
      />
      </div>
    </div>
  );
});
