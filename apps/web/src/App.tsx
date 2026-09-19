import React, { useState, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { NavPage, PersonaId, TaskItem, Agent, ChatMessage } from './types/cai-workspace';
import {
  initialAgents,
  initialTasks,
  initialSources,
  initialPersonas,
} from './data/caiWorkspaceData';
import { Sidebar } from './components/workspace/Sidebar';
import { Topbar } from './components/workspace/Topbar';
import { WorkspaceView } from './components/workspace/WorkspaceView';
import { ConversationView } from './components/workspace/ConversationView';
import { SAMPLE_CONVERSATIONS, ConversationItem } from './components/workspace/AgentSidebarSection';
import { TasksView } from './components/workspace/TasksView';
import { AgentsView } from './components/workspace/AgentsView';
import { StudioView } from './components/workspace/StudioView';
import { ToolsView } from './components/workspace/ToolsView';
import { SettingsView } from './components/workspace/SettingsView';
import { Inspector } from './components/workspace/Inspector';
import { NewTaskModal } from './components/workspace/NewTaskModal';

type Connection = 'checking' | 'ready' | 'failed';

export default function App() {
  const { t } = useTranslation();
  // Navigation & Data states
  const [currentPage, setCurrentPage] = useState<NavPage>('workspace');
  const [currentPersonaId, setCurrentPersonaId] = useState<PersonaId>('owner');
  const [selectedAgentId, setSelectedAgentId] = useState<string | null>('nova');
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [activeConversationId, setActiveConversationId] = useState<string>('working-group');
  const [isInspectorOpen, setIsInspectorOpen] = useState(true);
  const [theme, setTheme] = useState<'light' | 'dark'>('light');
  const [isNewTaskModalOpen, setIsNewTaskModalOpen] = useState(false);

  const [agents, setAgents] = useState<Agent[]>(initialAgents);
  const [tasks, setTasks] = useState<TaskItem[]>(initialTasks);

  const [conversationMessages, setConversationMessages] = useState<Record<string, ChatMessage[]>>({
    'working-group': [
      {
        id: 'msg-1',
        sender: 'agent',
        agentId: 'nova',
        agentName: 'Nova',
        agentRole: 'Team Coordinator',
        text: 'Chào bạn! Đội ngũ tác tử Nova, Atlas và Sage đã sẵn sàng. Bạn có thể yêu cầu phân tích số liệu kinh doanh, kiểm tra đơn hàng hoặc theo dõi biến động doanh số bất kỳ lúc nào.',
        timestamp: '10:00 AM',
      },
      {
        id: 'msg-2',
        sender: 'user',
        text: 'Cho tôi xem tổng quan số liệu doanh số và tăng trưởng người dùng tháng này.',
        timestamp: '10:02 AM',
      },
      {
        id: 'msg-3',
        sender: 'agent',
        agentId: 'atlas',
        agentName: 'Atlas',
        agentRole: 'Research Analyst',
        text: 'Dựa trên báo cáo viễn trắc hệ thống mới nhất, doanh thu tháng 8/2022 đạt $128,430 (+18.5% MoM), vượt mục tiêu $120k. Tổng số người dùng hoạt động đạt 10,920 người với hơn 30.4k phiên làm việc.\n\nDưới đây là widget biểu đồ số liệu trực quan để bạn kiểm tra chi tiết:',
        timestamp: '10:02 AM',
        widget: 'analytics_chart',
        widgetData: {
          defaultTab: 'sales',
          selectedYear: '2022',
        },
      },
    ],
    'atlas-comparison': [
      {
        id: 'msg-ac-1',
        sender: 'agent',
        agentId: 'atlas',
        agentName: 'Atlas',
        agentRole: 'Research Analyst',
        text: 'Tôi đã tổng hợp các tiêu chí so sánh nhà cung cấp đám mây. Bạn có cần trích xuất số liệu chi phí hoặc ước tính hiệu suất không?',
        timestamp: '09:30 AM',
      },
    ],
  });
  const sources = initialSources;
  const personas = initialPersonas;
  const currentPersona = personas[currentPersonaId] || personas.owner;

  // API Health status (for backend connection contract)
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

  // Theme toggle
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

  // Selection handlers
  const handleSelectAgent = (agentId: string) => {
    setSelectedAgentId(agentId);
    setSelectedTaskId(null);
    setIsInspectorOpen(true);
  };

  const handleSelectTask = (task: TaskItem) => {
    setSelectedTaskId(task.id);
    setIsInspectorOpen(true);
  };

  const handleApproveTask = (taskId: string) => {
    setTasks((prev) =>
      prev.map((t) =>
        t.id === taskId
          ? {
            ...t,
            status: 'done',
            approval: false,
            doneSteps: t.steps.length,
            step: 'Approved and published',
          }
          : t
      )
    );
  };

  const handleResolveTask = (taskId: string) => {
    setTasks((prev) =>
      prev.map((t) =>
        t.id === taskId
          ? { ...t, status: 'progress', input: false, step: 'Proceeding with evaluation' }
          : t
      )
    );
  };

  const isAnalyticsQuery = (text: string) => {
    const lower = text.toLowerCase();
    const keywords = [
      'số liệu', 'doanh thu', 'doanh số', 'biểu đồ', 'chart', 'thống kê',
      'người dùng', 'đơn hàng', 'khách hàng', 'tăng trưởng', 'kpi', 'báo cáo',
      'analytics', 'metrics', 'revenue', 'sales', 'users', 'orders', 'growth', 'telemetry'
    ];
    return keywords.some((kw) => lower.includes(kw));
  };

  const handleSendMessage = (text: string, convId?: string) => {
    const targetConvId = convId || activeConversationId;
    const now = new Date();
    const timeStr = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

    const userMsg: ChatMessage = {
      id: `user-${Date.now()}`,
      sender: 'user',
      text,
      timestamp: timeStr,
    };

    setConversationMessages((prev) => ({
      ...prev,
      [targetConvId]: [...(prev[targetConvId] || []), userMsg],
    }));

    // AI response
    setTimeout(() => {
      const isAnalytics = isAnalyticsQuery(text);
      let aiMsg: ChatMessage;

      if (isAnalytics) {
        const lower = text.toLowerCase();
        let defaultTab: 'sales' | 'users' | 'overview' = 'sales';
        if (lower.includes('người dùng') || lower.includes('users') || lower.includes('phiên') || lower.includes('hoạt động')) {
          defaultTab = 'users';
        } else if (lower.includes('tổng quan') || lower.includes('kpi') || lower.includes('chỉ số') || lower.includes('tóm tắt')) {
          defaultTab = 'overview';
        }

        aiMsg = {
          id: `agent-${Date.now()}`,
          sender: 'agent',
          agentId: 'atlas',
          agentName: 'Atlas',
          agentRole: 'Research & Analytics Specialist',
          text: `Dựa trên dữ liệu viễn trắc thời gian thực từ hệ thống tác tử, tôi đã tổng hợp báo cáo phân tích theo yêu cầu của bạn:\n\n• Doanh thu tháng hiện tại: $128,430 (+18.5% so với tháng trước)\n• Đơn hàng hoàn tất: 1,240 đơn hàng (tỷ lệ duyệt tự động 95.1%)\n• Người dùng hoạt động: 10,920 người dùng (~30,400 phiên làm việc)\n\nDưới đây là widget biểu đồ số liệu tương tác để bạn trực tiếp theo dõi các xu hướng:`,
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
          widget: 'analytics_chart',
          widgetData: {
            defaultTab,
            selectedYear: '2022',
          },
        };
      } else {
        aiMsg = {
          id: `agent-${Date.now()}`,
          sender: 'agent',
          agentId: 'nova',
          agentName: 'Nova',
          agentRole: 'Team Coordinator',
          text: `Tôi đã ghi nhận yêu cầu của bạn: "${text}". Tôi đang phối hợp với các tác tử chuyên môn để phân rã nhiệm vụ và tổng hợp kết quả. Nếu bạn cần trích xuất số liệu hay xem biểu đồ phân tích, chỉ cần hỏi tôi bất kỳ lúc nào!`,
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        };
      }

      setConversationMessages((prev) => ({
        ...prev,
        [targetConvId]: [...(prev[targetConvId] || []), aiMsg],
      }));
    }, 400);
  };

  const handleAssignWork = (prompt: string) => {
    if (isAnalyticsQuery(prompt)) {
      setActiveConversationId('working-group');
      setCurrentPage('conversation');
      handleSendMessage(prompt, 'working-group');
      return;
    }

    const newId = `CAI-${100 + tasks.length + 1}`;
    const newTask: TaskItem = {
      id: newId,
      title: prompt,
      agent: 'nova',
      status: 'progress',
      step: 'Decomposing plan and routing to specialists',
      scope: 'Core team',
      date: 'Just now',
      sources: ['requirements'],
      summary: prompt,
      steps: ['Analyze executive intent', 'Assign subtasks', 'Synthesize outcome'],
      doneSteps: 1,
    };
    setTasks((prev) => [newTask, ...prev]);
    setSelectedTaskId(newId);
    setIsInspectorOpen(true);
  };

  const handleCreateTask = (title: string, agentId: string, summary: string) => {
    const newId = `CAI-${100 + tasks.length + 1}`;
    const newTask: TaskItem = {
      id: newId,
      title,
      agent: agentId,
      status: 'progress',
      step: 'Initiating execution',
      scope: 'Core team',
      date: 'Just now',
      sources: ['requirements'],
      summary: summary || title,
      steps: ['Initialize task', 'Execute workflow', 'Deliver results'],
      doneSteps: 1,
    };
    setTasks((prev) => [newTask, ...prev]);
    setSelectedTaskId(newId);
    setIsInspectorOpen(true);
  };

  const activeTask = tasks.find((t) => t.id === selectedTaskId) || null;
  const activeAgent =
    agents.find((a) => a.id === selectedAgentId) ||
    agents.find((a) => a.alias === selectedAgentId) ||
    null;

  return (
    <div className="app-shell">
      {/* 1. Left Minimalist Sidebar */}
      <Sidebar
        currentPage={currentPage}
        onSelectPage={setCurrentPage}
        currentPersona={currentPersona}
        onSelectPersona={setCurrentPersonaId}
        personas={personas}
        tasks={tasks}
        activeConversationId={activeConversationId}
        onSelectConversation={(c) => {
          setActiveConversationId(c.id);
          setCurrentPage('conversation');
        }}
      />

      {/* 2. Main Content Area */}
      <div className="app-body">
        <Topbar
          currentPage={currentPage}
          theme={theme}
          onToggleTheme={toggleTheme}
          isInspectorOpen={isInspectorOpen}
          onToggleInspector={() => setIsInspectorOpen((v) => !v)}
          currentPersona={currentPersona}
          notificationCount={tasks.filter((t) => t.approval || t.input).length}
          tasks={tasks}
          agents={agents}
          onSelectTask={(task) => {
            setSelectedTaskId(task.id);
            setIsInspectorOpen(true);
          }}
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
                currentPersona={currentPersona}
                agents={agents}
                tasks={tasks}
                selectedAgentId={selectedAgentId}
                theme={theme}
                onSelectAgent={handleSelectAgent}
                onSelectTask={handleSelectTask}
                onApproveTask={handleApproveTask}
                onResolveTask={handleResolveTask}
                onViewAllTasks={() => setCurrentPage('tasks')}
                onOpenStudio={() => setCurrentPage('studio')}
                onOpenNewTask={() => setIsNewTaskModalOpen(true)}
                onAssignWork={handleAssignWork}
              />
            )}

            {currentPage === 'conversation' && (
              <ConversationView
                conversation={
                  SAMPLE_CONVERSATIONS.find((c) => c.id === activeConversationId) ||
                  SAMPLE_CONVERSATIONS[0]
                }
                messages={conversationMessages[activeConversationId] || []}
                onSendMessage={handleSendMessage}
                currentPersona={currentPersona}
                agents={agents}
                theme={theme}
              />
            )}

            {currentPage === 'tasks' && (
              <TasksView
                tasks={tasks}
                agents={agents}
                onSelectTask={handleSelectTask}
                onOpenNewTask={() => setIsNewTaskModalOpen(true)}
              />
            )}

            {currentPage === 'agents' && (
              <AgentsView agents={agents} onSelectAgent={handleSelectAgent} />
            )}

            {currentPage === 'studio' && (
              <StudioView
                agents={agents}
                tasks={tasks}
                selectedAgentId={selectedAgentId}
                onSelectAgent={handleSelectAgent}
              />
            )}

            {currentPage === 'tools' && <ToolsView sources={sources} />}

            {currentPage === 'settings' && <SettingsView currentPersona={currentPersona} />}
          </main>

          {/* 3. Right-hand Context Inspector */}
          {isInspectorOpen && (
            <Inspector
              selectedAgent={activeTask ? null : activeAgent}
              selectedTask={activeTask}
              onClose={() => setIsInspectorOpen(false)}
              onSelectAgent={handleSelectAgent}
              onSelectTask={handleSelectTask}
              allAgents={agents}
              allTasks={tasks}
              sources={sources}
              currentPersona={currentPersona}
              onApproveTask={handleApproveTask}
              onResolveTask={handleResolveTask}
            />
          )}
        </div>
      </div>

      {/* New Task Modal */}
      <NewTaskModal
        isOpen={isNewTaskModalOpen}
        onClose={() => setIsNewTaskModalOpen(false)}
        agents={agents}
        onCreateTask={handleCreateTask}
      />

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
            onClick={() => setAttempt((v) => v + 1)}
            className="underline hover:text-blue-300 ml-1 text-[11px]"
          >
            {t('health.retry', 'Thử lại')}
          </button>
        )}
      </aside>
    </div>
  );
}
