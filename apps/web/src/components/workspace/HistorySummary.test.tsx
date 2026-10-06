import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { ConversationSummaryView, Message, RequestView } from '../../api/client';
import type { TimelineEntry } from './conversationTimeline';
import { HistorySummaryMarker, SummarizingNotice, summaryMarkerPositions } from './HistorySummary';

/** Dữ liệu tổng hợp cho test; không phải dữ liệu thật. */
const SUMMARY: ConversationSummaryView = {
  agent_id: 'sample-orchestrator', version: 2, covers_through_sequence: 12, turns_covered: 4, model: 'gpt-5.6-luna',
  created_at: '2000-01-01T00:00:00Z',
  lines: [
    { kind: 'conclusion', text: 'Hỏi: số xe sáng nay → Kết luận: 42 xe [S3]', source_refs: [], requester_ref: 'u1' },
    { kind: 'open_item', text: 'Chờ số liệu trạm sạc', source_refs: [], requester_ref: 'u1' },
  ],
};

function message(sequence: number): Message {
  return {
    message_id: `m${sequence}`, conversation_id: 'conv-1', sequence, author_ref: 'u1', request_id: 'req-1', run_id: null,
    kind: 'message', text: `tin ${sequence}`, content_ref: null, source_refs: [], created_at: '2000-01-01T00:00:00Z',
    attachments: [],
  } as Message;
}

const REQUEST = {
  request_id: 'req-9', conversation_id: 'conv-1', requester_id: 'u1', enqueue_sequence: 9, target_agent_id: 'a',
  status: 'active', run_id: null, version: 1, summarizing: true,
} as RequestView;

describe('Tóm tắt hội thoại (Spec 055 §7)', () => {
  it('mốc "Đã tóm tắt N lượt trước" mở được bản tóm tắt chỉ đọc', () => {
    render(<HistorySummaryMarker summary={SUMMARY} />);
    const marker = screen.getByTestId('history-summary-marker');
    expect(marker).toHaveTextContent('Đã tóm tắt 4 lượt trước');
    expect(screen.queryByRole('region', { name: 'Bản tóm tắt cuộc trò chuyện' })).toBeNull();
    fireEvent.click(within(marker).getByRole('button', { name: 'Xem bản tóm tắt' }));
    const panel = screen.getByRole('region', { name: 'Bản tóm tắt cuộc trò chuyện' });
    expect(panel).toHaveTextContent('Hỏi → kết luận');
    expect(panel).toHaveTextContent('Kết luận: 42 xe [S3]');
    expect(panel).toHaveTextContent('Việc còn mở');
    // Chỉ xem: không có ô sửa.
    expect(within(panel).queryByRole('textbox')).toBeNull();
    fireEvent.click(within(marker).getByRole('button', { name: 'Ẩn bản tóm tắt' }));
    expect(screen.queryByRole('region', { name: 'Bản tóm tắt cuộc trò chuyện' })).toBeNull();
  });

  it('mốc đặt sau mục cuối có tin đã được tóm', () => {
    const entries: TimelineEntry[] = [10, 12, 14].map((sequence) => (
      { kind: 'message', key: `m${sequence}`, time: message(sequence).created_at, message: message(sequence) }));
    expect([...summaryMarkerPositions(entries, [SUMMARY]).keys()]).toEqual(['m12']);
    expect(summaryMarkerPositions(entries, [{ ...SUMMARY, covers_through_sequence: 3 }]).size).toBe(0);
  });

  it('hiện "Đang tóm tắt hội thoại…" khi lượt chờ tóm tắt', () => {
    const { rerender } = render(<SummarizingNotice requests={[REQUEST]} />);
    expect(screen.getByRole('status')).toHaveTextContent('Đang tóm tắt cuộc trò chuyện…');
    rerender(<SummarizingNotice requests={[{ ...REQUEST, summarizing: false }]} />);
    expect(screen.queryByTestId('history-summarizing')).toBeNull();
  });
});
