import React, { useState, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { NavPage, PersonaId, TaskItem, Agent } from './types/cai-workspace';
import {
  initialAgents,
  initialTasks,
  initialSources,
  initialPersonas,
} from './data/caiWorkspaceData';
import { Sidebar } from './components/workspace/Sidebar';
import { Topbar } from './components/workspace/Topbar';
import { WorkspaceView } from './components/workspace/WorkspaceView';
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
  const [isInspectorOpen, setIsInspectorOpen] = useState(true);
  const [theme, setTheme] = useState<'light' | 'dark'>('light');
  const [isNewTaskModalOpen, setIsNewTaskModalOpen] = useState(false);

  const [agents, setAgents] = useState<Agent[]>(initialAgents);
  const [tasks, setTasks] = useState<TaskItem[]>(initialTasks);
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
    } else {
      document.documentElement.removeAttribute('data-theme');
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

  const handleAssignWork = (prompt: string) => {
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
  const activeAgent = agents.find((a) => a.id === selectedAgentId) || null;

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
        />

        <div className="workspace-container">
          <main id="main" className="p-6 md:p-8 flex-1 overflow-y-auto">
            {currentPage === 'workspace' && (
              <WorkspaceView
                currentPersona={currentPersona}
                agents={agents}
                tasks={tasks}
                selectedAgentId={selectedAgentId}
                onSelectAgent={handleSelectAgent}
                onSelectTask={handleSelectTask}
                onViewAllTasks={() => setCurrentPage('tasks')}
                onOpenStudio={() => setCurrentPage('studio')}
                onOpenNewTask={() => setIsNewTaskModalOpen(true)}
                onAssignWork={handleAssignWork}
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
            className={`w-2 h-2 rounded-full ${
              connection === 'ready'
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
