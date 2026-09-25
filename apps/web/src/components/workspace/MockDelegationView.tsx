import React, { useCallback, useEffect, useRef, useState } from 'react';
import type { Persona } from '../../types/cai-workspace';
import { ConversationView } from './ConversationView';
import { MockDataBadge } from '../common/MockDataBadge';
import {
  MOCK_AGENT_SKILLS,
  MOCK_DEFAULT_PROMPT,
  buildMockApprovedFrames,
  buildMockFrames,
  mockConversation,
  type MockFrame,
} from '../../data/mockDelegationScenario';

const ARRIVAL_FRAME_INDEX = 5;

const loadMockSkills = async (agentId: string) => MOCK_AGENT_SKILLS[agentId] ?? [];

/**
 * Phát lại kịch bản giao việc coordinator → specialist bằng dữ liệu mô phỏng, không gọi API.
 * Gõ tin nhắn để phát lại với nội dung khác; "Mở phiếu duyệt" coi như human đã duyệt.
 */
export const MockDelegationView: React.FC<{ currentPersona: Persona }> = ({ currentPersona }) => {
  const [prompt, setPrompt] = useState(MOCK_DEFAULT_PROMPT);
  // Mở trang ở frame "SharePoint specialist xong": activeStep = 2, thấy đủ completed/current/upcoming.
  const [frame, setFrame] = useState<MockFrame | null>(() => buildMockFrames(currentPersona.id)[ARRIVAL_FRAME_INDEX]);
  const [phase, setPhase] = useState<'idle' | 'playing' | 'awaiting' | 'done'>('idle');
  const timers = useRef<number[]>([]);

  const clearTimers = () => { timers.current.forEach(id => window.clearTimeout(id)); timers.current = []; };
  useEffect(() => clearTimers, []);

  const play = useCallback((frames: MockFrame[], onEnd: () => void) => {
    clearTimers();
    setPhase('playing');
    let elapsed = 0;
    frames.forEach((item, index) => {
      elapsed += item.delayMs;
      timers.current.push(window.setTimeout(() => {
        setFrame(item);
        if (index === frames.length - 1) onEnd();
      }, elapsed));
    });
  }, []);

  const start = useCallback((text: string) => {
    setPrompt(text);
    play(buildMockFrames(currentPersona.id, text), () => setPhase('awaiting'));
  }, [currentPersona.id, play]);

  const approve = useCallback(() => {
    if (phase !== 'awaiting') return;
    play(buildMockApprovedFrames(currentPersona.id, prompt), () => setPhase('done'));
  }, [currentPersona.id, phase, play, prompt]);

  const reset = () => { clearTimers(); setFrame(null); setPhase('idle'); };

  return (
    <div className="space-y-2">
      <div className="max-w-6xl mx-auto flex h-8 items-center gap-2 overflow-hidden text-xs">
        <MockDataBadge reason="Coordinator điều phối SharePoint và KB specialist rồi chờ human duyệt. Số liệu, nguồn và skill chỉ minh họa, không gọi API." />
        <button type="button" className="btn primary !h-7 text-xs" onClick={() => start(prompt)}>
          {phase === 'idle' ? 'Bắt đầu mô phỏng' : 'Phát lại'}
        </button>
        <button type="button" className="btn ghost !h-7 text-xs" disabled={phase !== 'awaiting'} onClick={approve}>
          Duyệt phiếu (mô phỏng)
        </button>
        <button type="button" className="btn ghost !h-7 text-xs" onClick={reset}>Xóa</button>
        <span className="truncate text-[var(--muted-foreground)]">Bước: {frame?.label ?? 'Chưa bắt đầu'}</span>
      </div>
      <ConversationView
        conversation={frame ? mockConversation : null}
        targetAgentId={mockConversation.target_agent_id}
        onChangeTargetAgent={() => {}}
        history={frame?.history ?? []}
        outbox={[]}
        requests={frame?.requests ?? []}
        runs={frame?.runs ?? {}}
        sending={phase === 'playing' && !frame}
        replyPending={false}
        error={null}
        polling={frame?.polling ?? false}
        pollExhausted={false}
        onResumePolling={() => {}}
        onSendMessage={start}
        onOpenApproval={approve}
        onReply={() => {}}
        currentPersona={currentPersona}
        loadSkills={loadMockSkills}
        heightClassName="h-[calc(100vh-var(--topbar-height)-4.5rem)]"
      />
    </div>
  );
};
