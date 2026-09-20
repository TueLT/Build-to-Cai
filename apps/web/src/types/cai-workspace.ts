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

/**
 * Danh tính tạm của môi trường local: giá trị dùng làm header `X-Dev-User`.
 * Đây là principal thật của backend demo (configs/policies, seed_demo.py), không phải persona UI.
 */
export type PersonaId = 'user-van-hanh' | 'user-nhan-luc';

export interface Persona {
  id: PersonaId;
  name: string;
  full: string;
  initials: string;
  /** Hiển thị đúng giá trị X-Dev-User để người dùng biết đang gọi API bằng danh tính nào. */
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

/**
 * Trạng thái của TaskItem **mô phỏng** (chỉ dùng cho Agent Studio / cây phân cấp).
 * Trạng thái task thật lấy từ `TaskStatus` của contract (src/api/client.ts).
 */
export type MockTaskStatus = 'progress' | 'review' | 'waiting' | 'done' | 'planned';

/** Task mô phỏng cho các màn chưa có route backend; task thật dùng `TaskView` của contract. */
export interface TaskItem {
  id: string;
  title: string;
  agent: string;
  status: MockTaskStatus;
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
