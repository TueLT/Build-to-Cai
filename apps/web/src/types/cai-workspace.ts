export type NavPage = 'workspace' | 'conversation' | 'tasks' | 'agents' | 'studio' | 'tools' | 'settings';

export interface ChatMessage {
  id: string;
  sender: 'user' | 'agent';
  agentId?: string;
  agentName?: string;
  agentRole?: string;
  agentColor?: string;
  text: string;
  timestamp: string;
  widget?: 'analytics_chart' | null;
  widgetData?: {
    defaultTab?: 'sales' | 'users' | 'overview';
    selectedYear?: '2021' | '2022';
  };
}

export type PersonaId = 'owner' | 'member' | 'reviewer';

export interface Persona {
  id: PersonaId;
  name: string;
  full: string;
  initials: string;
  role: string;
}

export type AgentStatus = 'running' | 'waiting' | 'review' | 'idle';

export interface Agent {
  id: string;
  name: string;
  role: string;
  parent: string | null;
  color: string;
  status: AgentStatus;
  tags: string[];
  owner: string;
  description: string;
  tools: string[];
  scope: string;
  routines: string[];
  skills: string[];
  private?: boolean;
  tier?: string;
  currentAction?: string;
  currentActionBadge?: string;
  frame?: 'idle' | 'laptop' | 'mailA';
  scheme?: string;
  alias?: string;
}

export type TaskStatus = 'progress' | 'review' | 'waiting' | 'done' | 'planned';

export interface TaskItem {
  id: string;
  title: string;
  agent: string;
  status: TaskStatus;
  step: string;
  scope: string;
  date: string;
  sources: string[];
  summary: string;
  steps: string[];
  doneSteps: number;
  approval?: boolean;
  output?: boolean;
  outputStage?: string;
  input?: boolean;
  private?: boolean;
}

export interface SourceItem {
  id: string;
  name: string;
  system: string;
  location: string;
  excerpt: string;
  private?: boolean;
}

export interface NodePosition {
  id: string;
  x: number;
  y: number;
  agent: Agent;
}
