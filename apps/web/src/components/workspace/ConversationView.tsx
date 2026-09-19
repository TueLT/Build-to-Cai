import React, { useState, useRef, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { Agent, ChatMessage, Persona } from '../../types/cai-workspace';
import { ConversationItem } from './AgentSidebarSection';
import { AnalyticsChartWidget } from './AnalyticsChartWidget';
import { MorphIcon } from '../common/MorphIcon';
import {
  Send,
  Sparkles,
  Bot,
  User,
  TrendingUp,
  BarChart3,
  Users,
  CheckCircle2,
  Paperclip,
} from 'lucide';

interface ConversationViewProps {
  conversation: ConversationItem;
  messages: ChatMessage[];
  onSendMessage: (text: string) => void;
  currentPersona: Persona;
  agents: Agent[];
  theme?: 'light' | 'dark';
}

export const ConversationView: React.FC<ConversationViewProps> = ({
  conversation,
  messages,
  onSendMessage,
  currentPersona,
  agents,
  theme = 'light',
}) => {
  const { t } = useTranslation();
  const [inputValue, setInputValue] = useState('');
  const messagesEndRef = useRef<HTMLDivElement>(null);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!inputValue.trim()) return;
    onSendMessage(inputValue.trim());
    setInputValue('');
  };

  const handleQuickPrompt = (prompt: string) => {
    onSendMessage(prompt);
  };

  // Find participants
  const participantAgents = agents.filter((a) => conversation.agents?.includes(a.id));

  return (
    <div className="flex flex-col h-[calc(100vh-var(--topbar-height)-2rem)] max-w-5xl mx-auto rounded-xl border border-[var(--border)] bg-[var(--card)] shadow-xs overflow-hidden">
      {/* Conversation Header */}
      <div className="px-5 py-3.5 border-b border-[var(--border)] bg-[var(--sidebar)] flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-lg bg-[var(--blue-soft)] text-[var(--blue)] flex items-center justify-center font-bold text-sm">
            <MorphIcon icon={Sparkles} size={18} />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-semibold text-[var(--foreground)] tracking-tight">
                {conversation.title}
              </h2>
              <span className="capitalize px-1.5 py-0.5 rounded text-[10px] font-medium bg-[var(--secondary)] text-[var(--muted-foreground)] border border-[var(--border)]">
                {conversation.kind}
              </span>
            </div>
            <p className="text-xs text-[var(--muted-foreground)] flex items-center gap-1.5 mt-0.5">
              <span>Đang kết nối:</span>
              {participantAgents.length > 0 ? (
                participantAgents.map((ag) => (
                  <span key={ag.id} className="font-medium text-[var(--foreground)]">
                    {ag.name} ({ag.role})
                  </span>
                ))
              ) : (
                <span className="font-medium text-[var(--foreground)]">Nova (Team Coordinator)</span>
              )}
            </p>
          </div>
        </div>

        {/* Live status badge */}
        <div className="flex items-center gap-2">
          <span className="flex items-center gap-1.5 text-xs text-emerald-600 dark:text-emerald-400 bg-emerald-500/10 border border-emerald-500/20 px-2 py-1 rounded-full font-medium">
            <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
            Agent Active
          </span>
        </div>
      </div>

      {/* Messages Feed */}
      <div className="flex-1 p-4 md:p-6 overflow-y-auto space-y-4 bg-[var(--background)]">
        {messages.map((msg) => {
          const isUser = msg.sender === 'user';
          return (
            <div
              key={msg.id}
              className={`flex items-start gap-3 ${isUser ? 'flex-row-reverse' : 'flex-row'}`}
            >
              {/* Avatar */}
              <div
                className={`w-8 h-8 rounded-full flex items-center justify-center flex-none text-xs font-semibold ${
                  isUser
                    ? 'bg-[var(--blue)] text-white'
                    : 'bg-zinc-800 text-white dark:bg-zinc-700'
                }`}
              >
                {isUser ? currentPersona.initials : <MorphIcon icon={Bot} size={16} />}
              </div>

              {/* Message Bubble */}
              <div className={`max-w-[85%] ${isUser ? 'items-end' : 'items-start'}`}>
                <div className="flex items-center gap-2 mb-1">
                  <span className="text-xs font-medium text-[var(--foreground)]">
                    {isUser ? currentPersona.name : msg.agentName || 'AI Agent'}
                  </span>
                  {msg.agentRole && (
                    <span className="text-[10px] text-[var(--muted-foreground)]">
                      • {msg.agentRole}
                    </span>
                  )}
                  <span className="text-[10px] text-[var(--muted-foreground)]">
                    {msg.timestamp}
                  </span>
                </div>

                <div
                  className={`p-3.5 rounded-2xl text-xs sm:text-sm leading-relaxed ${
                    isUser
                      ? 'bg-[var(--blue)] text-white rounded-tr-xs shadow-xs'
                      : 'bg-[var(--card)] text-[var(--foreground)] border border-[var(--border)] rounded-tl-xs shadow-xs'
                  }`}
                >
                  <p className="whitespace-pre-line">{msg.text}</p>

                  {/* Render Widget if message has analytics widget */}
                  {msg.widget === 'analytics_chart' && (
                    <AnalyticsChartWidget
                      initialTab={msg.widgetData?.defaultTab || 'sales'}
                      initialYear={msg.widgetData?.selectedYear || '2022'}
                      theme={theme}
                    />
                  )}
                </div>
              </div>
            </div>
          );
        })}
        <div ref={messagesEndRef} />
      </div>

      {/* Quick Prompts Suggestions */}
      <div className="px-4 py-2 bg-[var(--card)] border-t border-[var(--border)]/60 flex items-center gap-2 overflow-x-auto no-scrollbar">
        <span className="text-[11px] font-medium text-[var(--muted-foreground)] flex-none">
          Gợi ý hỏi AI:
        </span>
        <button
          type="button"
          onClick={() => handleQuickPrompt('Cho tôi xem số liệu doanh thu và đơn hàng')}
          className="flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs bg-[var(--secondary)] text-[var(--foreground)] hover:bg-[var(--sidebar-accent)] border border-[var(--border)] transition-colors flex-none"
        >
          <MorphIcon icon={BarChart3} size={12} className="text-[var(--blue)]" />
          <span>📊 Số liệu doanh thu & đơn hàng</span>
        </button>

        <button
          type="button"
          onClick={() => handleQuickPrompt('Biểu đồ biến động doanh số qua các tháng')}
          className="flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs bg-[var(--secondary)] text-[var(--foreground)] hover:bg-[var(--sidebar-accent)] border border-[var(--border)] transition-colors flex-none"
        >
          <MorphIcon icon={TrendingUp} size={12} className="text-[var(--purple)]" />
          <span>📈 Biến động doanh số</span>
        </button>

        <button
          type="button"
          onClick={() => handleQuickPrompt('Thống kê hoạt động người dùng và các phiên làm việc')}
          className="flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs bg-[var(--secondary)] text-[var(--foreground)] hover:bg-[var(--sidebar-accent)] border border-[var(--border)] transition-colors flex-none"
        >
          <MorphIcon icon={Users} size={12} className="text-[var(--green)]" />
          <span>👥 Hoạt động người dùng</span>
        </button>

        <button
          type="button"
          onClick={() => handleQuickPrompt('Tổng quan các chỉ số KPI hiệu suất của đội ngũ')}
          className="flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs bg-[var(--secondary)] text-[var(--foreground)] hover:bg-[var(--sidebar-accent)] border border-[var(--border)] transition-colors flex-none"
        >
          <MorphIcon icon={CheckCircle2} size={12} className="text-[var(--amber)]" />
          <span>📌 Tổng quan KPI</span>
        </button>
      </div>

      {/* Input Composer Box */}
      <form
        onSubmit={handleSubmit}
        className="p-3 bg-[var(--sidebar)] border-t border-[var(--border)] flex items-center gap-2"
      >
        <div className="flex-1 relative flex items-center">
          <input
            type="text"
            value={inputValue}
            onChange={(e) => setInputValue(e.target.value)}
            placeholder={t(
              'conversation.placeholder',
              'Hỏi bất kỳ điều gì hoặc yêu cầu phân tích số liệu (ví dụ: "Cho tôi xem biểu đồ doanh số")…'
            )}
            className="w-full pl-3.5 pr-10 py-2.5 text-xs sm:text-sm bg-[var(--background)] border border-[var(--border)] rounded-lg text-[var(--foreground)] placeholder-[var(--muted-foreground)] focus:outline-none focus:ring-1 focus:ring-[var(--blue)] focus:border-[var(--blue)] transition-colors"
          />
        </div>
        <button
          type="submit"
          disabled={!inputValue.trim()}
          className="px-4 py-2.5 bg-[var(--blue)] text-white text-xs font-semibold rounded-lg hover:opacity-90 disabled:opacity-40 disabled:cursor-not-allowed transition-all flex items-center gap-1.5 flex-none shadow-xs"
        >
          <span>{t('conversation.send', 'Gửi')}</span>
          <MorphIcon icon={Send} size={14} />
        </button>
      </form>
    </div>
  );
};
