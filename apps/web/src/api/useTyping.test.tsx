import { act, render, renderHook, screen } from '@testing-library/react';
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TYPING_REPORT_MS, TYPING_TTL_MS, useTypingPeers, useTypingReporter } from './useTyping';
import { WorkspaceStreamContext, parseTyping, type TypingEvent, type TypingListener, type WorkspaceStream } from './useWorkspaceStream';
import * as client from './client';
import { TypingIndicator } from '../components/workspace/TypingIndicator';

/** Stream giả: giữ listener `conversation.typing` mà hook đăng ký qua context. */
function fakeStream() {
  const listeners = new Set<TypingListener>();
  const value: WorkspaceStream = {
    revision: 0, status: 'live', retry: vi.fn(), subscribeAnswerDeltas: () => () => {}, subscribeReasoningDeltas: () => () => {},
    subscribeActivity: () => () => {},
    subscribeTyping: (listener) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    subscribePlanDrafting: () => () => {}, subscribeNotifications: () => () => {},
  };
  const push = (event: TypingEvent) => act(() => { for (const listener of listeners) listener(event); });
  const frame = (user_id: string, typing: boolean, conversation_id = 'conv-1') =>
    push({ kind: 'typing', frame: { conversation_id, user_id, typing } });
  return { value, push, frame, size: () => listeners.size };
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

describe('parseTyping', () => {
  it('chỉ nhận frame đúng hình dạng', () => {
    expect(parseTyping({ conversation_id: 'c', user_id: 'u', typing: true })).toEqual({ conversation_id: 'c', user_id: 'u', typing: true });
    expect(parseTyping({ conversation_id: 'c', user_id: 'u', typing: 'yes' })).toBeNull();
    expect(parseTyping({ conversation_id: '', user_id: 'u', typing: true })).toBeNull();
    expect(parseTyping({ conversation_id: 'c', typing: true })).toBeNull();
  });
});

describe('useTypingPeers', () => {
  const setup = (enabled = true) => {
    const stream = fakeStream();
    const wrapper = ({ children }: { children: React.ReactNode }) => (
      <WorkspaceStreamContext.Provider value={stream.value}>{children}</WorkspaceStreamContext.Provider>);
    const hook = renderHook(() => useTypingPeers('conv-1', 'me', enabled), { wrapper });
    return { stream, ...hook };
  };

  it('hiện người khác đang nhập, bỏ khi họ thôi, không hiện chính mình hay hội thoại khác', () => {
    const { stream, result } = setup();
    stream.frame('quan-ly', true);
    stream.frame('truong-xuong', true);
    stream.frame('me', true);
    stream.frame('ai-do', true, 'conv-khac');
    expect(result.current).toEqual(['quan-ly', 'truong-xuong']);
    stream.frame('quan-ly', false);
    expect(result.current).toEqual(['truong-xuong']);
  });

  it('tự hết hạn khi không có nhịp mới (frame có thể mất), nhịp mới gia hạn', () => {
    const { stream, result } = setup();
    stream.frame('quan-ly', true);
    act(() => { vi.advanceTimersByTime(TYPING_TTL_MS - 1000); });
    stream.frame('quan-ly', true);
    act(() => { vi.advanceTimersByTime(TYPING_TTL_MS - 1000); });
    expect(result.current).toEqual(['quan-ly']);
    act(() => { vi.advanceTimersByTime(1500); });
    expect(result.current).toEqual([]);
  });

  it('kết nối stream mất (reset) thì xóa hết chỉ báo; tắt hook thì bỏ đăng ký', () => {
    const { stream, result, rerender } = setup();
    stream.frame('quan-ly', true);
    stream.push({ kind: 'reset' });
    expect(result.current).toEqual([]);
    expect(stream.size()).toBe(1);
    const off = setup(false);
    expect(off.stream.size()).toBe(0);
    rerender();
  });
});

describe('useTypingReporter', () => {
  const setup = () => {
    const spy = vi.spyOn(client, 'setTyping').mockResolvedValue(undefined);
    const hook = renderHook(() => useTypingReporter('conv-1', 'me', true));
    return { spy, ...hook };
  };

  it('báo ngay khi bắt đầu gõ, giới hạn nhịp khi còn gõ, báo lại sau mỗi chu kỳ', () => {
    const { spy, result } = setup();
    act(() => { result.current.typed('x'); result.current.typed('xy'); result.current.typed('xyz'); });
    expect(spy).toHaveBeenCalledTimes(1);
    expect(spy).toHaveBeenLastCalledWith('conv-1', true, { devUser: 'me' });
    act(() => { vi.advanceTimersByTime(TYPING_REPORT_MS + 10); result.current.typed('xyzw'); });
    expect(spy).toHaveBeenCalledTimes(2);
  });

  it('xóa hết chữ hoặc gửi tin thì báo thôi nhập đúng một lần', () => {
    const { spy, result } = setup();
    act(() => { result.current.typed('a'); });
    act(() => { result.current.typed('  '); });
    expect(spy).toHaveBeenLastCalledWith('conv-1', false, { devUser: 'me' });
    act(() => { result.current.stopped(); });
    expect(spy).toHaveBeenCalledTimes(2);
    act(() => { result.current.typed('b'); });
    act(() => { result.current.stopped(); });
    expect(spy).toHaveBeenCalledTimes(4);
  });

  it('rời hội thoại khi đang gõ dở thì báo thôi; lỗi mạng không làm hỏng việc soạn tin', async () => {
    const spy = vi.spyOn(client, 'setTyping').mockRejectedValue(new Error('offline'));
    const { result, unmount } = renderHook(() => useTypingReporter('conv-1', 'me', true));
    expect(() => act(() => { result.current.typed('a'); })).not.toThrow();
    unmount();
    expect(spy).toHaveBeenLastCalledWith('conv-1', false, { devUser: 'me' });
  });

  it('hội thoại riêng (không bật) không gửi gì', () => {
    const spy = vi.spyOn(client, 'setTyping').mockResolvedValue(undefined);
    const { result } = renderHook(() => useTypingReporter('conv-1', 'me', false));
    act(() => { result.current.typed('abc'); });
    expect(spy).not.toHaveBeenCalled();
  });
});

describe('TypingIndicator', () => {
  it('không có ai thì không hiện; một, hai, nhiều người thì ghép câu đúng', () => {
    const { rerender } = render(<TypingIndicator names={[]} />);
    expect(screen.queryByTestId('typing-indicator')).not.toBeInTheDocument();
    rerender(<TypingIndicator names={['Quản lý']} />);
    expect(screen.getByTestId('typing-indicator')).toHaveTextContent('Quản lý đang nhập…');
    rerender(<TypingIndicator names={['Quản lý', 'Trưởng xưởng']} />);
    expect(screen.getByTestId('typing-indicator')).toHaveTextContent('Quản lý và Trưởng xưởng đang nhập…');
    rerender(<TypingIndicator names={['Quản lý', 'Trưởng xưởng', 'Giám đốc']} />);
    expect(screen.getByTestId('typing-indicator')).toHaveTextContent('Quản lý và 2 người khác đang nhập…');
  });
});
