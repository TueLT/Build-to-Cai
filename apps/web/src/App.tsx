import React, { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { NavPage, PersonaId } from './types/cai-workspace';
import { mockAgents, mockSources, mockTasks } from './data/caiWorkspaceData';
import {
  ApiError,
  NotificationView,
  POLL_INTERVAL_MS,
  POLL_MAX_ATTEMPTS,
  RequestView,
  RunView,
  TaskView,
  createConversation,
  getRun,
  getTask,
  listNotifications,
  listRequests,
  listTasks,
  markNotificationRead,
  postMessage,
  proposalIdForRun,
  type ConversationView as ConversationResource,
} from './api/client';
import { DEFAULT_DEV_USER, DEFAULT_TARGET_AGENT_ID, DEV_PERSONAS } from './api/identities';
import { useApiResource } from './api/useApiResource';
import { Sidebar } from './components/workspace/Sidebar';
import { Topbar } from './components/workspace/Topbar';
import { WorkspaceView } from './components/workspace/WorkspaceView';
import { ConversationView, type SentMessage } from './components/workspace/ConversationView';
import { TasksView } from './components/workspace/TasksView';
import { AgentsView } from './components/workspace/AgentsView';
import { StudioView } from './components/workspace/StudioView';
import { ToolsView } from './components/workspace/ToolsView';
import { SettingsView } from './components/workspace/SettingsView';
import { Inspector } from './components/workspace/Inspector';
import { NewTaskModal } from './components/workspace/NewTaskModal';
import { ApprovalPanel } from './components/workspace/ApprovalPanel';
import { TERMINAL_REQUEST_STATUSES, TERMINAL_RUN_STATUSES } from './components/workspace/apiLabels';

type Connection = 'checking' | 'ready' | 'failed';

function toApiError(cause: unknown): ApiError {
  return cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });
}

export default function App() {
  const { t } = useTranslation();

  // --- Điều hướng và giao diện ---
  const [currentPage, setCurrentPage] = useState<NavPage>('workspace');
  const [devUser, setDevUser] = useState<PersonaId>(DEFAULT_DEV_USER);
  const [selectedAgentId, setSelectedAgentId] = useState<string | null>('master-1');
  const [selectedTask, setSelectedTask] = useState<TaskView | null>(null);
  const [isInspectorOpen, setIsInspectorOpen] = useState(true);
  const [theme, setTheme] = useState<'light' | 'dark'>('light');
  const [isNewTaskModalOpen, setIsNewTaskModalOpen] = useState(false);
  const [activeProposalId, setActiveProposalId] = useState<string | null>(null);

  const currentPersona = DEV_PERSONAS[devUser];

  // --- Health của API (giữ nguyên contract kiểm tra kết nối) ---
  const [connection, setConnection] = useState<Connection>('checking');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    setConnection('checking');

    async function checkHealth() {
      try {
        const response = await fetch('/api/health', { signal: controller.signal });
        if (!response.ok) throw new Error('API không sẵn sàng');
        const body: unknown = await response.json();
        if (
          !body ||
          typeof body !== 'object' ||
          !('status' in body) ||
          body.status !== 'ok' ||
          !('service' in body) ||
          body.service !== 'cai-api'
        ) {
          throw new Error('Response không hợp lệ');
        }
        if (active) setConnection('ready');
      } catch {
        if (active) setConnection('failed');
      }
    }

    void checkHealth();
    return () => {
      active = false;
      controller.abort();
    };
  }, [attempt]);

  // --- Dữ liệu thật ---
  const tasksResource = useApiResource(
    (signal) => listTasks({ devUser, signal }),
    [devUser]
  );
  const tasks: TaskView[] = tasksResource.data?.items ?? [];

  const notificationsResource = useApiResource(
    (signal) => listNotifications({ devUser, signal }),
    [devUser]
  );
  const notifications: NotificationView[] = notificationsResource.data?.items ?? [];

  const selectedTaskId = selectedTask?.task_id ?? null;
  const taskDetailResource = useApiResource<TaskView | null>(
    (signal) => (selectedTaskId ? getTask(selectedTaskId, { devUser, signal }) : Promise.resolve(null)),
    [selectedTaskId, devUser]
  );

  // --- Hội thoại thật ---
  const [conversation, setConversation] = useState<ConversationResource | null>(null);
  const [targetAgentId, setTargetAgentId] = useState(DEFAULT_TARGET_AGENT_ID);
  const [outbox, setOutbox] = useState<SentMessage[]>([]);
  const [requests, setRequests] = useState<RequestView[]>([]);
  const [runs, setRuns] = useState<Record<string, RunView>>({});
  const [sending, setSending] = useState(false);
  const [conversationError, setConversationError] = useState<ApiError | null>(null);
  const [polling, setPolling] = useState(false);
  const [pollAttempt, setPollAttempt] = useState(0);
  const [pollExhausted, setPollExhausted] = useState(false);

  // Đổi danh tính là đổi quyền: bỏ hội thoại cũ thay vì hiển thị dữ liệu của người khác.
  useEffect(() => {
    setConversation(null);
    setOutbox([]);
    setRequests([]);
    setRuns({});
    setPolling(false);
    setPollExhausted(false);
    setSelectedTask(null);
    setActiveProposalId(null);
  }, [devUser]);

  const startPolling = useCallback(() => {
    setPollAttempt(0);
    setPollExhausted(false);
    setPolling(true);
  }, []);

  // Polling tạm thay cho SSE (chưa có GET /stream). Dừng khi mọi request/run đã ở trạng thái cuối
  // hoặc đang chờ người xử lý, và dừng hẳn sau POLL_MAX_ATTEMPTS để UI không treo vô hạn.
  useEffect(() => {
    if (!polling || !conversation) return;
    let active = true;
    let timer = 0;
    const controller = new AbortController();
    const conversationId = conversation.conversation_id;

    const poll = async () => {
      try {
        const page = await listRequests(conversationId, { devUser, signal: controller.signal });
        if (!active) return;
        setRequests(page.items);
        setConversationError(null);

        const runIds = page.items
          .map((item) => item.run_id)
          .filter((value): value is string => Boolean(value));
        const runViews = await Promise.all(
          runIds.map((runId) => getRun(runId, { devUser, signal: controller.signal }))
        );
        if (!active) return;
        setRuns((previous) => {
          const next = { ...previous };
          for (const run of runViews) next[run.run_id] = run;
          return next;
        });

        const settled =
          page.items.every((item) => TERMINAL_REQUEST_STATUSES.includes(item.status)) &&
          runViews.every(
            (run) => TERMINAL_RUN_STATUSES.includes(run.status) || run.status === 'waiting_human'
          );
        if (settled) {
          setPolling(false);
          tasksResource.reload();
          notificationsResource.reload();
          return;
        }
      } catch (cause) {
        if (!active || controller.signal.aborted) return;
        setConversationError(toApiError(cause));
        setPolling(false);
        return;
      }

      if (!active) return;
      if (pollAttempt + 1 >= POLL_MAX_ATTEMPTS) {
        setPolling(false);
        setPollExhausted(true);
        return;
      }
      timer = window.setTimeout(() => {
        if (active) setPollAttempt((value) => value + 1);
      }, POLL_INTERVAL_MS);
    };

    void poll();
    return () => {
      active = false;
      controller.abort();
      if (timer) window.clearTimeout(timer);
    };
    // tasksResource/notificationsResource.reload là hàm ổn định của useApiResource.
  }, [polling, pollAttempt, conversation, devUser]);

  const sendMessage = useCallback(
    async (text: string) => {
      setSending(true);
      setConversationError(null);
      const localId = `local-${Date.now()}`;
      const sentAt = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
      setOutbox((previous) => [...previous, { localId, text, sentAt }]);

      try {
        let target = conversation;
        if (!target) {
          target = await createConversation(targetAgentId, { devUser });
          setConversation(target);
        }
        const accepted = await postMessage(
          target.conversation_id,
          { text, target_agent_id: targetAgentId },
          { devUser }
        );
        setOutbox((previous) =>
          previous.map((item) =>
            item.localId === localId ? { ...item, requestId: accepted.request_id } : item
          )
        );
        startPolling();
      } catch (cause) {
        const error = toApiError(cause);
        setConversationError(error);
        setOutbox((previous) =>
          previous.map((item) => (item.localId === localId ? { ...item, error } : item))
        );
      } finally {
        setSending(false);
      }
    },
    [conversation, devUser, startPolling, targetAgentId]
  );

  const handleAssignWork = useCallback(
    (prompt: string) => {
      setCurrentPage('conversation');
      void sendMessage(prompt);
    },
    [sendMessage]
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

  const handleOpenNotificationTarget = useCallback(
    (notification: NotificationView) => {
      if (notification.kind.startsWith('approval')) {
        setActiveProposalId(notification.target_ref);
        return;
      }
      // kind "task.assigned" trỏ tới task_id; mở bảng task để đọc bằng quyền hiện tại.
      const target = tasks.find((task) => task.task_id === notification.target_ref) ?? null;
      setSelectedTask(target);
      setCurrentPage('tasks');
      setIsInspectorOpen(true);
      if (!target) tasksResource.reload();
    },
    [tasks, tasksResource]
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
    setSelectedTask(null);
    setIsInspectorOpen(true);
  };

  const handleSelectTask = (task: TaskView) => {
    setSelectedTask(task);
    setIsInspectorOpen(true);
  };

  const activeAgent = selectedTask
    ? null
    : mockAgents.find((agent) => agent.id === selectedAgentId) ??
      mockAgents.find((agent) => agent.alias === selectedAgentId) ??
      null;

  const pendingTaskCount = tasks.filter(
    (task) => task.status === 'open' || task.status === 'waiting'
  ).length;

  return (
    <div className="app-shell">
      <Sidebar
        currentPage={currentPage}
        onSelectPage={setCurrentPage}
        currentPersona={currentPersona}
        onSelectPersona={setDevUser}
        personas={DEV_PERSONAS}
        pendingTaskCount={pendingTaskCount}
        activeConversationId={conversation?.conversation_id ?? null}
        onSelectConversation={() => setCurrentPage('conversation')}
      />

      <div className="app-body">
        <Topbar
          currentPage={currentPage}
          theme={theme}
          onToggleTheme={toggleTheme}
          isInspectorOpen={isInspectorOpen}
          onToggleInspector={() => setIsInspectorOpen((value) => !value)}
          notifications={notifications}
          notificationsLoading={notificationsResource.loading}
          notificationsError={notificationsResource.error ?? notificationActionError}
          onReloadNotifications={notificationsResource.reload}
          onMarkNotificationRead={(id) => void handleMarkNotificationRead(id)}
          onOpenNotificationTarget={handleOpenNotificationTarget}
          onViewAllTasks={() => setCurrentPage('tasks')}
        />

        <div className="workspace-container">
          <main
            id="main"
            className={`flex-1 ${
              currentPage === 'workspace'
                ? 'overflow-hidden p-0 h-[calc(100vh-var(--topbar-height))] relative'
                : 'p-6 md:p-8 overflow-y-auto'
            }`}
          >
            {currentPage === 'workspace' && (
              <WorkspaceView
                tasks={tasks}
                tasksLoading={tasksResource.loading}
                tasksError={tasksResource.error}
                onReloadTasks={tasksResource.reload}
                selectedAgentId={selectedAgentId}
                theme={theme}
                sending={sending}
                onSelectAgent={handleSelectAgent}
                onSelectTask={handleSelectTask}
                onViewAllTasks={() => setCurrentPage('tasks')}
                onAssignWork={handleAssignWork}
              />
            )}

            {currentPage === 'conversation' && (
              <ConversationView
                conversation={conversation}
                targetAgentId={targetAgentId}
                onChangeTargetAgent={setTargetAgentId}
                outbox={outbox}
                requests={requests}
                runs={runs}
                sending={sending}
                error={conversationError}
                polling={polling}
                pollExhausted={pollExhausted}
                onResumePolling={startPolling}
                onSendMessage={(text) => void sendMessage(text)}
                onOpenApproval={(runId) => setActiveProposalId(proposalIdForRun(runId))}
                currentPersona={currentPersona}
              />
            )}

            {currentPage === 'tasks' && (
              <TasksView
                tasks={tasks}
                loading={tasksResource.loading}
                error={tasksResource.error}
                onReload={tasksResource.reload}
                onSelectTask={handleSelectTask}
                onOpenNewTask={() => setIsNewTaskModalOpen(true)}
              />
            )}

            {currentPage === 'agents' && (
              <AgentsView agents={mockAgents} onSelectAgent={handleSelectAgent} />
            )}

            {currentPage === 'studio' && (
              <StudioView
                agents={mockAgents}
                tasks={mockTasks}
                selectedAgentId={selectedAgentId}
                onSelectAgent={handleSelectAgent}
              />
            )}

            {currentPage === 'tools' && <ToolsView sources={mockSources} />}

            {currentPage === 'settings' && <SettingsView currentPersona={currentPersona} />}
          </main>

          {isInspectorOpen && (
            <Inspector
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
            />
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
          proposalId={activeProposalId}
          devUser={devUser}
          onClose={() => {
            setActiveProposalId(null);
            tasksResource.reload();
            notificationsResource.reload();
          }}
        />
      )}

      {/* Floating System Health Bar */}
      <aside
        aria-label={t('health.systemStatus', 'Trạng thái hệ thống')}
        className="fixed bottom-3 right-3 z-40 flex items-center gap-2 bg-zinc-900/90 text-white dark:bg-zinc-800/90 px-3 py-1.5 rounded-full text-xs shadow-md backdrop-blur border border-zinc-700/50"
      >
        <span role="status" aria-live="polite" className="inline-flex items-center gap-1.5">
          <span
            className={`w-2 h-2 rounded-full ${connection === 'ready'
                ? 'bg-emerald-400'
                : connection === 'failed'
                  ? 'bg-rose-500'
                  : 'bg-amber-400 animate-pulse'
              }`}
          />
          {connection === 'checking' && t('health.checking', 'Đang kiểm tra API…')}
          {connection === 'ready' && t('health.ready', 'API sẵn sàng')}
          {connection === 'failed' && t('health.failed', 'Không kết nối được API')}
        </span>
        {connection === 'failed' && (
          <button
            type="button"
            onClick={() => setAttempt((value) => value + 1)}
            className="underline hover:text-blue-300 ml-1 text-[11px]"
          >
            {t('health.retry', 'Thử lại')}
          </button>
        )}
      </aside>
    </div>
  );
}
