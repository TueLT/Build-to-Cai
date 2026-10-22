import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Bot, CheckSquare, CircleHelp, FileCog, Inbox, Keyboard, Languages, LayoutDashboard, LayoutGrid, LogOut, MessageSquare,
  MessageSquareHeart, MessageSquarePlus, Moon, Settings, ShieldCheck, Sun, Ticket, UserRound, Users,
} from 'lucide';
import type { ConversationView, MemberView, RoomView, TaskView } from '../../api/client';
import { runnableAgents, type AgentOption } from '../../api/useDirectory';
import type { SettingsSection } from '../settings/sections';
import { previewText } from './displayText';
import type { PaletteItem } from './CommandPalette';

/**
 * Mục của bảng lệnh (Spec 140 §3) dựng từ dữ liệu app đã tải: trang theo quyền (người quản trị chỉ có trang quản trị),
 * mục Cài đặt hiện được, hội thoại riêng và phòng, agent chạy được, thành viên là người, việc ở trang đầu, thao tác.
 * Từ khóa tiếng Anh/tiếng Việt thêm cho trang để gõ ngôn ngữ nào cũng ra.
 */
export interface PaletteSources {
  canViewAdmin: boolean;
  canUseTickets: boolean;
  settingsSections: SettingsSection[];
  conversations: ConversationView[];
  rooms: RoomView[];
  agents: AgentOption[];
  members: Map<string, MemberView>;
  tasks: TaskView[];
  theme: 'light' | 'dark';
  go: (path: string) => void;
  openConversation: (conversation: ConversationView) => void;
  openRoom: (room: RoomView) => void;
  startConversation: (agentId: string) => void;
  newConversation: () => void;
  openMember: (memberId: string) => void;
  openTask: (task: TaskView) => void;
  showShortcuts: () => void;
  sendFeedback: () => void;
  toggleLanguage: () => void;
  toggleTheme: () => void;
  signOut: () => void;
}

const RECENT_CONVERSATIONS = 5;

export function usePaletteItems(sources: PaletteSources): { items: PaletteItem[]; suggested: PaletteItem[] } {
  const { t, i18n } = useTranslation();
  const {
    canViewAdmin, canUseTickets, settingsSections, conversations, rooms, agents, members, tasks, theme,
    go, openConversation, openRoom, startConversation, newConversation, openMember, openTask, showShortcuts, sendFeedback,
    toggleLanguage, toggleTheme, signOut,
  } = sources;
  const language = i18n.language.startsWith('en') ? 'en' : 'vi';

  return useMemo(() => {
    const agentName = (id: string) => agents.find((agent) => agent.agent_id === id)?.name ?? members.get(id)?.display_name ?? id;
    const page = (id: string, path: string, labelKey: string, icon: PaletteItem['icon'], keywords: string, shortcut?: string): PaletteItem => ({
      id: `page:${id}`, kind: 'page', label: t(labelKey), keywords, icon, shortcut, run: () => go(path),
    });
    const pages: PaletteItem[] = canViewAdmin ? [
      page('overview', '/overview', 'nav.overview', LayoutDashboard, 'overview tong quan dashboard'),
      page('template', '/template', 'nav.template', FileCog, 'template mau'),
      page('admin', '/admin', 'nav.admin', ShieldCheck, 'admin quan tri'),
      ...(canUseTickets ? [page('tickets', '/tickets', 'nav.tickets', Ticket, 'tickets phieu yeu cau')] : []),
    ] : [
      page('workspace', '/workspace', 'nav.workspace', LayoutGrid, 'workspace home trang chinh', 'G H'),
      page('inbox', '/inbox', 'nav.inbox', Inbox, 'inbox needs you approvals can xu ly duyet cho toi', 'G I'),
      page('tasks', '/tasks', 'nav.tasks', CheckSquare, 'tasks cong viec viec', 'G T'),
      page('members', '/members', 'nav.members', Users, 'members thanh vien agents team doi', 'G M'),
      ...(canUseTickets ? [page('tickets', '/tickets', 'nav.tickets', Ticket, 'tickets phieu yeu cau')] : []),
    ];
    // Trợ giúp (Spec 140 §7) có cho mọi người, kể cả người quản trị.
    pages.push(page('help', '/help', 'nav.help', CircleHelp, 'help tro giup huong dan support ho tro faq'));
    const settings: PaletteItem[] = settingsSections.map((section) => ({
      id: `settings:${section.id}`, kind: 'page', icon: section.icon ?? Settings,
      label: `${t('nav.settings')}: ${t(`settings.nav.${section.id}`)}`, keywords: `settings cai dat ${section.id}`,
      shortcut: section.id === settingsSections[0]?.id ? 'G S' : undefined,
      run: () => go(`/settings/${section.path}`),
    }));
    const conversationItems: PaletteItem[] = conversations
      .slice().sort((a, b) => b.created_at.localeCompare(a.created_at))
      .map((conversation) => ({
        id: `conversation:${conversation.conversation_id}`, kind: 'conversation', icon: MessageSquare,
        label: previewText(conversation.title) || t('palette.untitledConversation'),
        hint: agentName(conversation.target_agent_id), keywords: agentName(conversation.target_agent_id),
        run: () => openConversation(conversation),
      }));
    const roomItems: PaletteItem[] = rooms.map((room) => ({
      id: `room:${room.room_id}`, kind: 'conversation', icon: Users, label: room.name, hint: t('palette.room'),
      keywords: 'room phong', run: () => openRoom(room),
    }));
    const agentItems: PaletteItem[] = runnableAgents(agents).map((agent) => ({
      id: `agent:${agent.agent_id}`, kind: 'agent', icon: Bot, label: agent.name,
      hint: t('palette.chatWith'), keywords: `${agent.description ?? ''} ${agent.agent_id}`,
      run: () => startConversation(agent.agent_id),
    }));
    const memberItems: PaletteItem[] = canViewAdmin ? [] : [...members.values()]
      .filter((member) => member.kind === 'user')
      .map((member) => ({
        id: `member:${member.member_id}`, kind: 'member', icon: UserRound, label: member.display_name,
        hint: member.position || undefined, keywords: member.google_email ?? '', run: () => openMember(member.member_id),
      }));
    const taskItems: PaletteItem[] = canViewAdmin ? [] : tasks.map((task) => ({
      id: `task:${task.task_id}`, kind: 'task', icon: CheckSquare, label: previewText(task.objective) || task.task_id,
      hint: t(`labels.taskStatus.${task.status}`, { defaultValue: task.status }), keywords: task.task_id, run: () => openTask(task),
    }));
    const actions: PaletteItem[] = [
      ...(canViewAdmin ? [] : [{
        id: 'action:new-conversation', kind: 'action' as const, icon: MessageSquarePlus, label: t('palette.actions.newConversation'),
        keywords: 'new chat hoi thoai moi', shortcut: 'N', run: newConversation,
      }]),
      { id: 'action:shortcuts', kind: 'action', icon: Keyboard, label: t('palette.actions.shortcuts'),
        keywords: 'keyboard shortcuts phim tat', shortcut: '?', run: showShortcuts },
      { id: 'action:feedback', kind: 'action', icon: MessageSquareHeart, label: t('palette.actions.sendFeedback'),
        keywords: 'feedback bug idea gop y bao loi y tuong', run: sendFeedback },
      { id: 'action:language', kind: 'action', icon: Languages,
        label: language === 'vi' ? 'Switch to English' : 'Chuyển sang tiếng Việt', keywords: 'language ngon ngu english tieng viet',
        run: toggleLanguage },
      { id: 'action:theme', kind: 'action', icon: theme === 'dark' ? Sun : Moon,
        label: theme === 'dark' ? t('palette.actions.lightTheme') : t('palette.actions.darkTheme'),
        keywords: 'theme dark light giao dien sang toi', run: toggleTheme },
      { id: 'action:sign-out', kind: 'action', icon: LogOut, label: t('palette.actions.signOut'),
        keywords: 'sign out log out dang xuat', run: signOut },
    ];
    const items = [...pages, ...settings, ...conversationItems, ...roomItems, ...agentItems, ...memberItems, ...taskItems, ...actions];
    const suggested = [...conversationItems.slice(0, RECENT_CONVERSATIONS), ...roomItems.slice(0, 3), ...pages, ...actions];
    return { items, suggested };
  }, [t, language, canViewAdmin, canUseTickets, settingsSections, conversations, rooms, agents, members, tasks, theme, go,
    openConversation, openRoom, startConversation, newConversation, openMember, openTask, showShortcuts, sendFeedback,
    toggleLanguage, toggleTheme, signOut]);
}
