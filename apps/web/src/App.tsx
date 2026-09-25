import { WorkspaceStreamContext, useWorkspaceStream } from './api/useWorkspaceStream';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { NavPage, PersonaId } from './types/cai-workspace';
import { mockAgents, mockSources, mockTasks } from './data/caiWorkspaceData';
import {
  ApiError,
  NotificationView,
  POLL_INTERVAL_MS,
  TaskView,
  getTask,
  createConversation,
  getAgentConfiguration,
  listNotifications,
  markNotificationRead,
} from './api/client';
import { DEV_PERSONAS } from './api/identities';
import { clearSession, loadSession, saveSession } from './auth/session';
import { LoginView } from './components/auth/LoginView';
import { useApiResource } from './api/useApiResource';
import { useTaskList } from './api/useTaskList';
import { useConversation } from './api/useConversation';
import { listConversations } from './api/client';
import { Sidebar } from './components/workspace/Sidebar';
import { Topbar } from './components/workspace/Topbar';
import { WorkspaceView } from './components/workspace/WorkspaceView';
import { ConversationView } from './components/workspace/ConversationView';
import { TasksView } from './components/workspace/TasksView';
import { AgentsView } from './components/workspace/AgentsView';
import { StudioView } from './components/workspace/StudioView';
import { ToolsView } from './components/workspace/ToolsView';
import { SettingsView } from './components/workspace/SettingsView';
import { Inspector } from './components/workspace/Inspector';
import { NewTaskModal } from './components/workspace/NewTaskModal';
import { ApprovalPanel } from './components/workspace/ApprovalPanel';

function toApiError(cause: unknown): ApiError {
  return cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });
}

// Phải khớp thời gian transition của .inspector-wrap trong styles.css.
const INSPECTOR_SLIDE_MS = 220;

// Inspector hiển thị chi tiết agent/task — không liên quan tới nội dung của các trang này.
const INSPECTOR_IRRELEVANT_PAGES: NavPage[] = ['agents', 'tools', 'settings', 'conversation'];

/** Mỗi tab có URL riêng để F5/deep link không rơi về workspace; router chưa chọn ở ADR 006/Q06,
 * đây là phần FE-only (điều hướng client), không đổi API/contract. */
function pathForPage(page: NavPage): string {
  if (page === 'workspace') return '/';
  if (page === 'conversation') return '/conversations/new';
  return `/${page}`;
}

function navPageFromPath(pathname: string): NavPage {
  if (pathname.startsWith('/conversations')) return 'conversation';
  if (pathname.startsWith('/tasks')) return 'tasks';
  if (pathname.startsWith('/agents')) return 'agents';
  if (pathname.startsWith('/studio')) return 'studio';
  if (pathname.startsWith('/tools')) return 'tools';
  if (pathname.startsWith('/settings')) return 'settings';
  return 'workspace';
}

export default function App() {
  // Phiên đăng nhập demo; null nghĩa là chưa đăng nhập. SSO thật chờ T05.
  const [session, setSession] = useState<PersonaId | null>(() => loadSession());

  // Dùng chung cho đăng nhập và cho việc đổi danh tính trong Sidebar, để phiên không lệch devUser.
  const handleSelectUser = useCallback((principalId: PersonaId) => {
    saveSession(principalId);
    setSession(principalId);
  }, []);

  const handleLogout = useCallback(() => {
    clearSession();
    setSession(null);
    // Cố ý không đụng data-theme: màn đăng nhập giữ nguyên theme đang dùng.
  }, []);

  return (
    <BrowserRouter>
      {session === null ? (
        <LoginView onSuccess={handleSelectUser} />
      ) : (
        <WorkspaceApp
          key={session}
          devUser={session}
          setDevUser={handleSelectUser}
          onLogout={handleLogout}
        />
      )}
    </BrowserRouter>
  );
}

function WorkspaceApp({
  devUser,
  setDevUser,
  onLogout,
}: {
  devUser: PersonaId;
  setDevUser: (user: PersonaId) => void;
  onLogout: () => void;
}) {
  // --- Điều hướng và giao diện ---
  const navigate = useNavigate();
  const location = useLocation();
  const currentPage = navPageFromPath(location.pathname);
  // Slug sau "/conversations/": id thật hoặc "new"; không dùng useParams vì Routes nằm cùng cấp.
  const conversationIdParam = location.pathname.startsWith('/conversations/')
    ? decodeURIComponent(location.pathname.slice('/conversations/'.length).split('/')[0] ?? '')
    : null;
  const [selectedAgentId, setSelectedAgentId] = useState<string | null>('master-1');
  const [selectedTask, setSelectedTask] = useState<TaskView | null>(null);
  // Agent thật (registry) đang mở hồ sơ ở Inspector; tách khỏi selectedAgentId của agent mô phỏng.
  const [selectedRegistryAgentId, setSelectedRegistryAgentId] = useState<string | null>(null);
  // Workspace chỉ dùng agent thật: không tự mở hồ sơ agent mô phỏng mặc định.
  const isWorkspaceHome = currentPage === 'workspace';
  const [isInspectorOpen, setIsInspectorOpen] = useState(true);
  // Drawer sidebar trên mobile (< 768px); không dùng ở desktop — xem `.sidebar-mobile-open` trong styles.css.
  const [isMobileSidebarOpen, setIsMobileSidebarOpen] = useState(false);
  // Đọc từ DOM thay vì hằng số: WorkspaceApp remount theo `key` nên state sẽ lệch khỏi
  // data-theme mà toggleTheme đã ghi (đổi danh tính, đăng xuất rồi đăng nhập lại).
  const [theme, setTheme] = useState<'light' | 'dark'>(() =>
    document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light'
  );
  const [isNewTaskModalOpen, setIsNewTaskModalOpen] = useState(false);
  const [activeProposalId, setActiveProposalId] = useState<string | null>(null);
  // Inspector cần mount trước rồi mới thêm class "open" ở khung hình sau (để CSS transition
  // chạy từ trạng thái đóng), và giữ mount thêm INSPECTOR_SLIDE_MS sau khi đóng để animation
  // trượt ra kịp chạy hết thay vì panel biến mất tức thì.
  const isInspectorRelevantPage = !INSPECTOR_IRRELEVANT_PAGES.includes(currentPage);
  const wantInspectorOpen = isInspectorOpen && isInspectorRelevantPage &&
    (!isWorkspaceHome || Boolean(selectedTask) || Boolean(selectedRegistryAgentId));
  const [isInspectorMounted, setIsInspectorMounted] = useState(wantInspectorOpen);
  const [isInspectorSlidIn, setIsInspectorSlidIn] = useState(false);
  const rafRef = useRef<number>(0);
  useEffect(() => {
    if (wantInspectorOpen) {
      setIsInspectorMounted(true);
      // Một rAF là chưa đủ: khi mount và đổi class xảy ra trong cùng lượt cập nhật, trình duyệt
      // có thể gộp cả hai vào một lần paint và bỏ qua transition. rAF lồng nhau đảm bảo khung
      // hình "đóng" đã được vẽ trước khi bật class "open".
      const raf1 = requestAnimationFrame(() => {
        const raf2 = requestAnimationFrame(() => setIsInspectorSlidIn(true));
        rafRef.current = raf2;
      });
      rafRef.current = raf1;
      return () => cancelAnimationFrame(rafRef.current);
    }
    setIsInspectorSlidIn(false);
    const timer = setTimeout(() => setIsInspectorMounted(false), INSPECTOR_SLIDE_MS);
    return () => clearTimeout(timer);
  }, [wantInspectorOpen]);

  const currentPersona = DEV_PERSONAS[devUser];
  // Menu "/" trong chat: skill_ids của agent đích, chỉ gọi khi người dùng gõ "/".
  const loadAgentSkills = useCallback(
    (agentId: string, signal: AbortSignal) => getAgentConfiguration(agentId, { devUser, signal }).then(config => config.skill_ids),
    [devUser]
  );

  const stream = useWorkspaceStream(devUser);

  // --- Dữ liệu thật ---
  // Task load theo trang: revision bump chỉ đọc lại trang đầu, "Tải thêm" mới kéo trang kế.
  const tasksResource = useTaskList(
    devUser, [stream.revision], stream.status === 'fallback' ? POLL_INTERVAL_MS : undefined
  );
  const tasks: TaskView[] = tasksResource.tasks;

  const notificationsResource = useApiResource(
    (signal) => listNotifications({ devUser, signal }),
    [devUser, stream.revision], stream.status === 'fallback' ? POLL_INTERVAL_MS : undefined
  );
  const notifications: NotificationView[] = notificationsResource.data?.items ?? [];

  const selectedTaskId = selectedTask?.task_id ?? null;
  const taskDetailResource = useApiResource<TaskView | null>(
    (signal) => (selectedTaskId ? getTask(selectedTaskId, { devUser, signal }) : Promise.resolve(null)),
    [selectedTaskId, devUser, stream.revision]
  );

  const conversationsResource = useApiResource(signal => listConversations({ devUser, signal }), [devUser, stream.revision]);
  const chat = useConversation(devUser, () => {
    tasksResource.reload(); notificationsResource.reload(); conversationsResource.reload();
  }, { revision: stream.revision, fallback: stream.status === 'fallback' });
  const { conversation, targetAgentId, setTargetAgentId, history, outbox, requests, runs,
    sending, error: conversationError, polling, pollExhausted, startPolling, sendMessage } = chat;

  // Đổi trang thì tự đóng Inspector — panel bên phải không nên "dính" sang tab khác.
  // Cũng tự đóng drawer sidebar mobile: mọi điều hướng từ Sidebar đều đi qua đây hoặc
  // goToConversation, nên không cần gắn onClick đóng drawer riêng lẻ trong Sidebar.tsx.
  const changePage = useCallback((page: NavPage) => {
    setIsInspectorOpen(false);
    setIsMobileSidebarOpen(false);
    navigate(pathForPage(page));
  }, [navigate]);

  const goToConversation = useCallback((conversationId: string) => {
    setIsInspectorOpen(false);
    setIsMobileSidebarOpen(false);
    navigate(`/conversations/${conversationId}`);
  }, [navigate]);

  // Đóng drawer sidebar mobile bằng phím Escape, cùng kiểu xử lý với popover thông báo ở Topbar.
  useEffect(() => {
    if (!isMobileSidebarOpen) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setIsMobileSidebarOpen(false);
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [isMobileSidebarOpen]);

  // "Giao việc mới" (Tasks tab) và composer workspace: luôn mở chat mới cho lượt giao việc,
  // không tái dụng hội thoại đang mở; task điều tra do backend sinh khi agent nhận việc (P01.6).
  const handleAssignWork = useCallback(
    (prompt: string) => {
      changePage('conversation');
      void sendMessage(prompt, { newConversation: true });
    },
    [sendMessage, changePage]
  );

  const [notificationActionError, setNotificationActionError] = useState<ApiError | null>(null);

  const handleMarkNotificationRead = useCallback(
    async (notificationId: string) => {
      setNotificationActionError(null);
      try {
        // Idempotent theo contract: gọi lại giữ nguyên read_at lần đầu.
        await markNotificationRead(notificationId, { devUser });
      } catch (cause) {
        setNotificationActionError(toApiError(cause));
      } finally {
        notificationsResource.reload();
      }
    },
    [devUser, notificationsResource]
  );

  // Chỉ tải + mở hội thoại theo id; điều hướng URL do goToConversation/effect đồng bộ bên dưới lo.
  const openConversationById = useCallback(async (id: string) => {
    setNotificationActionError(null);
    try {
      const page = await listConversations({ devUser });
      const item = page.items.find(item => item.conversation_id === id);
      if (!item) throw new ApiError(404, { message: 'Không tìm thấy hội thoại được phép truy cập.' });
      chat.openConversation(item); conversationsResource.reload();
    } catch (cause) { setNotificationActionError(toApiError(cause)); }
  }, [devUser, chat.openConversation, conversationsResource.reload]);

  // URL là nguồn sự thật cho hội thoại đang mở: khớp :conversationId với F5/deep link, và đẩy id
  // thật lên URL sau khi sendMessage tạo conversation mới từ "/conversations/new".
  useEffect(() => {
    if (currentPage !== 'conversation') return;
    if (!conversationIdParam || conversationIdParam === 'new') {
      if (conversation) navigate(`/conversations/${conversation.conversation_id}`, { replace: true });
      return;
    }
    if (conversation?.conversation_id !== conversationIdParam) {
      void openConversationById(conversationIdParam);
    }
  }, [currentPage, conversationIdParam, conversation, navigate, openConversationById]);

  const handleOpenNotificationTarget = useCallback(
    async (notification: NotificationView) => {
      if (['routine.alert', 'access.requested'].includes(notification.kind)) {
        goToConversation(notification.target_ref);
        return;
      }
      if (notification.kind.startsWith('approval')) {
        setActiveProposalId(notification.target_ref);
        return;
      }
      // kind "task.assigned" trỏ tới task_id; mở bảng task để đọc bằng quyền hiện tại.
      setNotificationActionError(null);
      try {
        const target = tasks.find((task) => task.task_id === notification.target_ref)
          ?? await getTask(notification.target_ref, { devUser });
        setSelectedTask(target);
        changePage('tasks');
        setIsInspectorOpen(true);
      } catch (cause) { setNotificationActionError(toApiError(cause)); }
    },
    [tasks, devUser, goToConversation, changePage]
  );

  const toggleTheme = () => {
    const nextTheme = theme === 'light' ? 'dark' : 'light';
    setTheme(nextTheme);
    if (nextTheme === 'dark') {
      document.documentElement.setAttribute('data-theme', 'dark');
      document.documentElement.classList.add('dark');
    } else {
      document.documentElement.removeAttribute('data-theme');
      document.documentElement.classList.remove('dark');
    }
  };

  const handleSelectAgent = (agentId: string) => {
    setSelectedAgentId(agentId);
    setSelectedRegistryAgentId(null);
    setSelectedTask(null);
    setIsInspectorOpen(true);
  };

  const handleSelectRegistryAgent = (agentId: string) => {
    setSelectedRegistryAgentId(agentId);
    setSelectedTask(null);
    setIsInspectorOpen(true);
  };

  // Mở hội thoại mới với agent thật: đặt agent đích rồi sang màn chat trống.
  const handleStartConversationWithAgent = (agentId: string) => {
    chat.openConversation(null);
    setTargetAgentId(agentId);
    changePage('conversation');
  };

  const handleSelectTask = (task: TaskView) => {
    setSelectedTask(task);
    setIsInspectorOpen(true);
  };

  const activeAgent = selectedTask || selectedRegistryAgentId || isWorkspaceHome
    ? null
    : mockAgents.find((agent) => agent.id === selectedAgentId) ??
      mockAgents.find((agent) => agent.alias === selectedAgentId) ??
      null;

  const pendingTaskCount = tasks.filter(
    (task) => task.status === 'open' || task.status === 'waiting'
  ).length;

  return (
    <WorkspaceStreamContext.Provider value={stream}>
    <div className="app-shell">
      {stream.status === 'fallback' && <div role="status" className="fixed bottom-12 left-4 z-50 p-2 rounded border bg-[var(--background)] text-xs">Cập nhật trực tiếp tạm ngắt; đang tải định kỳ. <button type="button" className="underline" onClick={stream.retry}>Kết nối lại</button></div>}
      {stream.status === 'denied' && <div role="alert" className="fixed bottom-12 left-4 z-50 p-2 rounded border bg-[var(--background)] text-xs">Không được phép mở luồng cập nhật. <button type="button" className="underline" onClick={stream.retry}>Thử lại</button></div>}
      <Sidebar
        currentPage={currentPage}
        onSelectPage={changePage}
        currentPersona={currentPersona}
        onSelectPersona={setDevUser}
        onLogout={onLogout}
        personas={DEV_PERSONAS}
        pendingTaskCount={pendingTaskCount}
        agents={mockAgents}
        activeConversationId={conversation?.conversation_id ?? null}
        conversations={conversationsResource.data?.items ?? []}
        conversationsLoading={conversationsResource.loading}
        conversationsError={conversationsResource.error}
        onReloadConversations={conversationsResource.reload}
        onNewConversation={() => { chat.openConversation(null); changePage('conversation'); }}
        onSelectConversation={item => { chat.openConversation(item); goToConversation(item.conversation_id); }}
        isMobileOpen={isMobileSidebarOpen}
        onCloseMobile={() => setIsMobileSidebarOpen(false)}
      />

      <div className="app-body">
        <Topbar
          currentPage={currentPage}
          theme={theme}
          onToggleTheme={toggleTheme}
          onToggleSidebar={() => setIsMobileSidebarOpen((value) => !value)}
          isInspectorOpen={wantInspectorOpen}
          onToggleInspector={() => setIsInspectorOpen((value) => !value)}
          showInspectorToggle={isInspectorRelevantPage}
          notifications={notifications}
          notificationsLoading={notificationsResource.loading}
          notificationsError={notificationsResource.error ?? notificationActionError}
          onReloadNotifications={notificationsResource.reload}
          onMarkNotificationRead={(id) => void handleMarkNotificationRead(id)}
          onOpenNotificationTarget={handleOpenNotificationTarget}
          onViewAllTasks={() => changePage('tasks')}
        />

        <div className="workspace-container">
          <main
            id="main"
            className={`flex-1 ${
              currentPage === 'workspace'
                ? 'overflow-hidden p-0 h-[calc(100vh-var(--topbar-height))] relative'
                : currentPage === 'conversation'
                  ? 'overflow-hidden px-6 pt-3 pb-0 md:px-8'
                  : 'p-6 md:p-8 overflow-y-auto'
            }`}
          >
            <Routes>
              <Route
                path="/"
                element={
                  <WorkspaceView
                    devUser={devUser}
                    currentPersona={currentPersona}
                    tasks={tasks}
                    tasksLoading={tasksResource.loading}
                    tasksError={tasksResource.error}
                    onReloadTasks={tasksResource.reload}
                    notifications={notifications}
                    notificationsLoading={notificationsResource.loading}
                    notificationsError={notificationsResource.error ?? notificationActionError}
                    onReloadNotifications={notificationsResource.reload}
                    onOpenNotificationTarget={handleOpenNotificationTarget}
                    onMarkNotificationRead={(id) => void handleMarkNotificationRead(id)}
                    conversations={conversationsResource.data?.items ?? []}
                    onOpenConversation={goToConversation}
                    onSelectTask={handleSelectTask}
                    onViewAllTasks={() => changePage('tasks')}
                    targetAgentId={targetAgentId}
                    onChangeTargetAgent={setTargetAgentId}
                    onAssignWork={handleAssignWork}
                    sending={sending}
                    loadSkills={loadAgentSkills}
                    theme={theme}
                    selectedAgentId={selectedRegistryAgentId}
                    onSelectAgent={handleSelectRegistryAgent}
                  />
                }
              />

              <Route
                path="/conversations/:conversationId"
                element={
                  <ConversationView
                    key={conversation?.conversation_id ?? "new"}
                    replyPending={Boolean(chat.pendingWait)}
                    conversation={conversation}
                    targetAgentId={targetAgentId}
                    onChangeTargetAgent={setTargetAgentId}
                    history={history}
                    outbox={outbox}
                    requests={requests}
                    runs={runs}
                    sending={sending}
                    error={conversationError}
                    polling={polling}
                    pollExhausted={pollExhausted}
                    onResumePolling={startPolling}
                    onSendMessage={(text) => void sendMessage(text)}
                    onOpenApproval={setActiveProposalId}
                    onReply={(run, text) => void chat.replyToRun(run, text)}
                    currentPersona={currentPersona}
                    loadSkills={loadAgentSkills}
                  />
                }
              />

              <Route
                path="/tasks"
                element={
                  <TasksView
                    tasks={tasks}
                    loading={tasksResource.loading}
                    error={tasksResource.error}
                    onReload={tasksResource.reload}
                    hasMore={tasksResource.hasMore}
                    loadingMore={tasksResource.loadingMore}
                    onLoadMore={tasksResource.loadMore}
                    onSelectTask={handleSelectTask}
                    onOpenNewTask={() => setIsNewTaskModalOpen(true)}
                  />
                }
              />

              <Route
                path="/agents"
                element={
                  <AgentsView devUser={devUser} onTryAgent={async (id) => {
                    try {
                      const conversation = await createConversation(id, { devUser });
                      chat.openConversation(conversation); goToConversation(conversation.conversation_id); conversationsResource.reload();
                    } catch (cause) { setNotificationActionError(toApiError(cause)); }
                  }} />
                }
              />

              <Route
                path="/studio"
                element={
                  <StudioView
                    agents={mockAgents}
                    tasks={mockTasks}
                    selectedAgentId={selectedAgentId}
                    onSelectAgent={handleSelectAgent}
                  />
                }
              />

              <Route path="/tools" element={<ToolsView sources={mockSources} />} />

              <Route path="/settings" element={<SettingsView currentPersona={currentPersona} />} />

              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </main>

          {wantInspectorOpen && (
            <div
              className="mobile-drawer-backdrop"
              onClick={() => setIsInspectorOpen(false)}
              aria-hidden="true"
            />
          )}

          {isInspectorMounted && (
            <div className={`inspector-wrap${isInspectorSlidIn ? ' open' : ''}`}>
              <Inspector
                devUser={devUser}
                onOpenConversation={id => goToConversation(id)}
                onStartAgentConversation={() => changePage('conversation')}
                onConfigureAgent={() => changePage('agents')}
                selectedAgent={activeAgent}
                selectedTask={selectedTask}
                taskDetail={taskDetailResource.data}
                taskDetailLoading={taskDetailResource.loading}
                taskDetailError={taskDetailResource.error}
                onReloadTaskDetail={taskDetailResource.reload}
                onClose={() => setIsInspectorOpen(false)}
                onSelectAgent={handleSelectAgent}
                onSelectTask={handleSelectTask}
                allAgents={mockAgents}
                allTasks={tasks}
                registryAgentId={selectedRegistryAgentId}
                onSelectRegistryAgent={handleSelectRegistryAgent}
                onStartConversationWithAgent={handleStartConversationWithAgent}
              />
            </div>
          )}
        </div>
      </div>

      <NewTaskModal
        isOpen={isNewTaskModalOpen}
        onClose={() => setIsNewTaskModalOpen(false)}
        targetAgentId={targetAgentId}
        onChangeTargetAgent={setTargetAgentId}
        sending={sending}
        error={conversationError}
        onSubmit={(text) => {
          setIsNewTaskModalOpen(false);
          handleAssignWork(text);
        }}
      />

      {activeProposalId && (
        <ApprovalPanel
          key={activeProposalId}
          proposalId={activeProposalId}
          onAccepted={chat.followDecision}
          devUser={devUser}
          onClose={() => {
            setActiveProposalId(null);
            tasksResource.reload();
            notificationsResource.reload();
          }}
        />
      )}
    </div>
    </WorkspaceStreamContext.Provider>
  );
}
