import { describe, expect, it } from 'vitest';
import type { AgentThreadSummary, Message, PlanView, RequestView, RunActivityItem, RunView } from '../../api/client';
import { buildConversationTimeline, groupTraces, isPlanMessage, planRevisions, type TimelineEntry } from './conversationTimeline';
import { groupRows, localDay, type RowItem } from './messageRows';

/** Spec 054 §3c: dòng thời gian theo thứ tự xảy ra. Dữ liệu tổng hợp. */
const USER = 'user-sample-manager';
const AGENT = 'sample-orchestrator';
const at = (minute: number) => `2026-10-03T08:${String(minute).padStart(2, '0')}:00Z`;

function message(id: string, sequence: number, extra: Partial<Message> = {}): Message {
  return { message_id: id, conversation_id: 'c', sequence, author_ref: AGENT, request_id: null, run_id: 'run-1',
    text: id, source_refs: [], created_at: at(sequence), kind: 'message', ...extra } as Message;
}

const ROOT = { run_id: 'run-1', status: 'running', agent_ref: AGENT, child_refs: ['run-2'], has_plan: false } as unknown as RunView;
const CHILD = { run_id: 'run-2', status: 'running', agent_ref: 'stock-analyst', child_refs: [] } as unknown as RunView;
const REQUEST = { request_id: 'req-1', requester_id: USER, run_id: 'run-1', enqueue_sequence: 1, status: 'active' } as RequestView;

const activities = (entries: TimelineEntry[]) =>
  entries.flatMap((entry) => (entry.kind === 'activity' ? [entry] : []));

describe('buildConversationTimeline', () => {
  it('gom tin theo request (kể cả câu trả lời không có request_id, qua cây run); câu tiến độ của agent gốc gộp vào dòng tóm tắt của lượt', () => {
    const history = [
      message('u1', 1, { author_ref: USER, request_id: 'req-1', run_id: null }),
      message('msg:run-1:progress:1', 2, { kind: 'progress' }),
      message('msg:run-2:wait:w:1', 3, { author_ref: 'stock-analyst', run_id: 'run-2', kind: 'question', request_id: 'req-1' }),
      message('reply', 4, { author_ref: USER, run_id: 'run-2' }),
      message('msg:run-1:progress:5', 5, { kind: 'progress' }),
      message('msg:run-1:final', 6, { kind: 'result' }),
    ];
    const { entries, pending } = buildConversationTimeline(history, [REQUEST], { 'run-1': ROOT, 'run-2': CHILD });
    expect(pending).toEqual([]);
    // Mỗi lượt (đoạn) một dòng tóm tắt đứng sau mục mới nhất của tiến trình; câu tiến độ không đứng riêng.
    expect(entries.map((entry) => entry.kind === 'message' ? entry.message.message_id : entry.kind)).toEqual([
      'u1', 'msg:run-2:wait:w:1', 'activity', 'reply', 'msg:run-1:final', 'activity', 'notices']);
    const [first, second] = activities(entries);
    expect(first.notes.map((note) => note.message_id)).toEqual(['msg:run-1:progress:1']);
    expect(first.window).toEqual({ from: null, until: at(4) });
    expect(first.current).toBe(false);
    expect(second.notes.map((note) => note.message_id)).toEqual(['msg:run-1:progress:5']);
    expect(second.span).toEqual({ from: at(4), to: at(6) });
  });

  it('đoạn không có câu tiến độ, không có trao đổi: không vẽ dòng rỗng, khoảng của nó gộp vào dòng sau', () => {
    const history = [
      message('u1', 1, { author_ref: USER, request_id: 'req-1', run_id: null }),
      message('msg:run-2:wait:w:1', 2, { author_ref: 'stock-analyst', run_id: 'run-2', kind: 'question', request_id: 'req-1' }),
      message('reply', 3, { author_ref: USER, run_id: 'run-2' }),
    ];
    const { entries } = buildConversationTimeline(history, [REQUEST], { 'run-1': ROOT, 'run-2': CHILD });
    expect(entries.map((entry) => entry.kind === 'message' ? entry.message.message_id : entry.kind)).toEqual([
      'u1', 'msg:run-2:wait:w:1', 'reply', 'activity', 'notices']);
    expect(activities(entries)[0].window).toEqual({ from: null, until: null });
  });

  it('tin kế hoạch: bản mới nhất là thẻ kế hoạch, bản cũ chỉ còn một dòng', () => {
    const planned = { ...ROOT, child_refs: [], has_plan: true } as RunView;
    const plan1 = message('msg:run-1:proposal:run-1:plan:1', 2, { kind: 'approval' });
    const plan2 = message('msg:run-1:proposal:run-1:plan:2', 3, { kind: 'approval' });
    expect(isPlanMessage(plan1)).toBe(true);
    expect(isPlanMessage(message('msg:run-1:proposal:run-1:proposal:1', 2, { kind: 'approval' }))).toBe(false);
    const { entries } = buildConversationTimeline(
      [message('u1', 1, { author_ref: USER, request_id: 'req-1', run_id: null }), plan1, plan2], [REQUEST],
      { 'run-1': planned });
    expect(entries.map((entry) => entry.kind === 'message' ? `${entry.kind}:${entry.compactPlan ?? false}` : entry.kind))
      .toEqual(['message:false', 'message:true', 'plan', 'activity', 'notices']);
  });
});

describe('buildConversationTimeline — phòng (Spec 055 §3)', () => {
  const thread = (id: string, extra: Partial<AgentThreadSummary> = {}) => ({
    thread_id: id, conversation_id: 'c', parent_thread_id: null, depth: 0, root_run_id: 'run-1', request_id: 'req-1',
    parent_run_id: 'run-1', child_run_id: `run-${id}`, from_agent_ref: AGENT, to_agent_ref: 'stock-analyst',
    objective_preview: id, status: 'working', wait_reason: null, message_count: 0, created_at: at(2), updated_at: at(2),
    with_state: 'working', with_ref: null, result_preview: null, requester_ref: USER, ...extra,
  } as AgentThreadSummary);
  const user = message('u1', 1, { author_ref: USER, request_id: 'req-1', run_id: null });
  const delegation = (id: string, sequence: number) => message(`msg:run-1:delegation:${id}`, sequence, {
    kind: 'delegation', thread_id: id, request_id: 'req-1', addressed_to: ['agent:stock-analyst'] });
  const childNote = (id: string, sequence: number, kind = 'progress') => message(`msg:run-${id}:${kind}:${sequence}`,
    sequence, { kind, thread_id: id, run_id: `run-${id}`, request_id: 'req-1', author_ref: 'stock-analyst',
      addressed_to: [`agent:${AGENT}`] } as Partial<Message>);
  const label = (entry: TimelineEntry) => entry.kind === 'message' ? entry.message.message_id
    : entry.kind === 'task' ? `task:${entry.thread.thread_id}` : entry.kind;

  it('tin giao việc thành thẻ việc; wireframe 04/10: tiến độ/kết quả của con, hỏi cha chỉ ở luồng; việc lồng chỉ ở khung luồng', () => {
    const nested = thread('n1', { parent_thread_id: 'a', depth: 1, parent_run_id: 'run-a' });
    const history = [user, message('msg:run-1:progress:2', 2, { kind: 'progress', request_id: 'req-1' }),
      delegation('a', 3), delegation('b', 4), childNote('a', 5), childNote('a', 6), childNote('b', 7),
      childNote('a', 8, 'ask_parent'), childNote('b', 9, 'result'),
      message('msg:run-a:delegation:n1', 10, { kind: 'delegation', thread_id: 'n1', run_id: 'run-a', request_id: 'req-1' }),
      childNote('n1', 11)];
    const { entries } = buildConversationTimeline(history, [REQUEST], { 'run-1': ROOT },
      [thread('a'), thread('b'), nested]);
    expect(entries.map(label)).toEqual(['u1', 'msg:run-1:progress:2', 'task:a', 'task:b', 'activity', 'notices']);
    expect(activities(entries)[0].notes).toEqual([]);
  });

  it.each(['running', 'succeeded'] as const)('hiện câu tổng quan trước từng đợt giao việc khi run %s, không lặp trong dòng lượt', (status) => {
    const history = [user,
      message('tool-note', 2, { kind: 'progress', request_id: 'req-1' }),
      message('overview-a', 3, { kind: 'progress', request_id: 'req-1' }),
      { ...delegation('a', 4), created_at: at(3) },
      childNote('a', 5, 'result'),
      message('overview-b', 6, { kind: 'progress', request_id: 'req-1' }),
      delegation('b', 7),
      message('final', 8, { kind: 'result', request_id: 'req-1' })];
    const { entries } = buildConversationTimeline(history, [REQUEST], { 'run-1': { ...ROOT, status } },
      [thread('a'), thread('b')]);
    expect(entries.map(label)).toEqual(['u1', 'overview-a', 'task:a', 'overview-b', 'task:b', 'final', 'activity', 'notices']);
    expect(activities(entries)[0].notes.map((note) => note.message_id)).toEqual(['tool-note']);
  });

  it('Spec 062 §2: việc giao theo kế hoạch không có thẻ việc riêng (thẻ bước dưới tin kế hoạch); câu "Tôi sẽ nhờ…" gộp vào dòng lượt', () => {
    const planned = { ...ROOT, has_plan: true } as RunView;
    const step = (number: number) => ({ step_id: `s${number}`, number, title: `Bước ${number}` });
    const history = [user,
      message('overview-a', 3, { kind: 'progress', request_id: 'req-1' }),
      { ...delegation('a', 4), created_at: at(4) },
      message('overview-b', 6, { kind: 'progress', request_id: 'req-1' }),
      delegation('b', 7),
      message('overview-c', 8, { kind: 'progress', request_id: 'req-1' }),
      delegation('c', 9)];
    const { entries } = buildConversationTimeline(history, [REQUEST], { 'run-1': planned },
      [thread('a', { plan_step: step(1) }), thread('b', { plan_step: step(2) }), thread('c')]);
    // Kế hoạch tự áp dụng (không có tin): đứng trước lúc bắt đầu thực hiện; việc c (không theo kế hoạch) vẫn là thẻ việc.
    expect(entries.map(label)).toEqual(['u1', 'plan', 'overview-c', 'task:c', 'activity', 'notices']);
    expect(activities(entries)[0].notes.map((note) => note.message_id)).toEqual(['overview-a', 'overview-b']);
    const plan = entries.find((entry) => entry.kind === 'plan')!;
    expect(plan.time).toBe(at(3));  // sau câu tiến độ mới nhất trước lần giao việc đầu theo kế hoạch
  });

  it('không dùng tiến độ của run khác làm câu tổng quan cho giao việc của agent gốc', () => {
    const history = [user, message('other-note', 2, { kind: 'progress', request_id: 'req-1', run_id: 'run-other' }),
      delegation('a', 3)];
    const { entries } = buildConversationTimeline(history, [REQUEST], { 'run-1': ROOT }, [thread('a')]);
    expect(entries.map(label)).toEqual(['u1', 'task:a', 'activity', 'notices']);
    expect(activities(entries)[0].notes.map((note) => note.message_id)).toEqual(['other-note']);
  });

  it('hội thoại cũ (không có tin giao việc): thẻ việc chèn theo lúc tạo assignment', () => {
    const history = [user, message('msg:run-1:progress:2', 2, { kind: 'progress', request_id: 'req-1' }),
      message('msg:run-1:final', 5, { kind: 'result', request_id: 'req-1' })];
    const { entries } = buildConversationTimeline(history, [REQUEST], { 'run-1': ROOT },
      [thread('old', { created_at: at(3) })]);
    expect(entries.map(label)).toEqual(['u1', 'task:old', 'msg:run-1:final', 'activity', 'notices']);
  });

  it('lọc theo người: chỉ request và tin của requester được chọn', () => {
    const other = { ...REQUEST, request_id: 'req-2', requester_id: 'user-khac', run_id: null, enqueue_sequence: 2 } as RequestView;
    const history = [user, message('u2', 2, { author_ref: 'user-khac', request_id: 'req-2', run_id: null })];
    const mine = buildConversationTimeline(history, [REQUEST, other], { 'run-1': ROOT }, [], USER);
    expect(mine.entries.map(label)).toEqual(['u1', 'activity', 'notices']);
    const theirs = buildConversationTimeline(history, [REQUEST, other], { 'run-1': ROOT }, [], 'user-khac');
    expect(theirs.entries.map(label)).toEqual(['u2', 'notices']);
  });

  it('phản hồi #13: đoạn kết thúc bằng câu agent hỏi người → dòng lượt biết người được hỏi (`endedAsking`)', () => {
    const history = [user, message('msg:run-1:progress:2', 2, { kind: 'progress', request_id: 'req-1' }),
      message('msg:run-1:wait:w:1', 3, { kind: 'question', request_id: 'req-1', addressed_to: ['user:user-xuong'] }),
      message('reply', 4, { author_ref: USER, run_id: 'run-1' })];
    const [first, second] = activities(buildConversationTimeline(history, [REQUEST], { 'run-1': ROOT }).entries);
    expect(first.endedAsking).toBe('user-xuong');
    expect(second.endedAsking).toBeNull();
  });
});

describe('buildConversationTimeline — phòng vòng 2 (mục F, G)', () => {
  const clock = (hour: number, minute: number, second = 0) =>
    new Date(Date.UTC(2026, 9, 4, hour, minute, second)).toISOString();
  const QX = 'user-qx';
  const TT = 'user-tt';
  const done = { ...ROOT, status: 'succeeded', child_refs: ['run-a'] } as RunView;
  const request = { ...REQUEST, requester_id: QX } as RequestView;
  const thread = (extra: Partial<AgentThreadSummary> = {}) => ({
    thread_id: 'a', conversation_id: 'c', parent_thread_id: null, depth: 0, root_run_id: 'run-1', request_id: 'req-1',
    parent_run_id: 'run-1', child_run_id: 'run-a', from_agent_ref: AGENT, to_agent_ref: 'stock-analyst',
    objective_preview: 'Tinh trang xe', status: 'done', wait_reason: null, message_count: 2, created_at: clock(7, 30),
    updated_at: clock(7, 33), with_state: 'done', with_ref: null, result_preview: 'Xe on dinh. Chi tiet.', requester_ref: QX,
    ...extra,
  } as AgentThreadSummary);
  const label = (entry: TimelineEntry) => entry.kind === 'message' ? entry.message.message_id
    : entry.kind === 'task' ? `task:${entry.thread.thread_id}` : entry.kind;
  const flow = [
    message('qx', 1, { author_ref: QX, request_id: 'req-1', run_id: null, created_at: clock(7, 29) }),
    message('msg:run-1:delegation:a', 2, { kind: 'delegation', thread_id: 'a', request_id: 'req-1', created_at: clock(7, 30),
      text: 'Tinh trang xe ca sang' }),
    // Người khác nhắn (không @ agent): tin lẻ, không thuộc request nào.
    message('tt', 3, { author_ref: TT, request_id: null, run_id: null, created_at: clock(7, 30, 30) }),
    message('msg:run-a:final', 4, { kind: 'result', thread_id: 'a', run_id: 'run-a', author_ref: 'stock-analyst',
      request_id: 'req-1', created_at: clock(7, 33), text: 'Xe on dinh. Chi tiet dai.' }),
    message('msg:run-1:final', 5, { kind: 'result', request_id: 'req-1', created_at: clock(7, 34) }),
  ];

  it('G: mỗi mục theo giờ của chính nó — tin 07:30 của người khác đứng trên câu trả lời 07:34 (không neo theo request)', () => {
    const { entries } = buildConversationTimeline(flow, [request], { 'run-1': done, 'run-a': CHILD }, [thread()]);
    // Bản Slack tối giản: con báo xong không còn dòng sự kiện riêng (trạng thái ở hàng "N trả lời").
    expect(entries.map(label)).toEqual(['qx', 'task:a', 'tt', 'msg:run-1:final', 'activity', 'notices']);
    // Dòng lượt đã xong gắn vào câu trả lời của agent gốc; không ở dải "đang làm".
    const [turn] = activities(entries);
    expect(turn.live).toBe(false);
    expect(turn.attachTo).toBe('msg:run-1:final');
  });

  it('G: lượt đang chạy là `live` (dải trên khung soạn), không gắn vào tin nào', () => {
    const running = { ...ROOT, status: 'waiting_children', child_refs: ['run-a'] } as RunView;
    const { entries } = buildConversationTimeline(flow.slice(0, 3), [request], { 'run-1': running },
      [thread({ status: 'working', with_state: 'working' })]);
    const [turn] = activities(entries);
    expect(turn.live).toBe(true);
    expect(turn.attachTo).toBeNull();
  });

});

describe('buildConversationTimeline — vết theo thời gian của lượt (Spec 062 D19–D22)', () => {
  const thread = (id: string, extra: Partial<AgentThreadSummary> = {}) => ({
    thread_id: id, conversation_id: 'c', parent_thread_id: null, depth: 0, root_run_id: 'run-1', request_id: 'req-1',
    parent_run_id: 'run-1', child_run_id: `run-${id}`, from_agent_ref: AGENT, to_agent_ref: 'stock-analyst',
    objective_preview: id, status: 'working', wait_reason: null, message_count: 1, created_at: at(3), updated_at: at(3),
    with_state: 'working', with_ref: null, result_preview: null, requester_ref: USER, ...extra,
  } as AgentThreadSummary);
  const item = (id: string, minute: number, extra: Partial<RunActivityItem> = {}) => ({
    step_id: id, run_id: 'run-1', agent_ref: AGENT, kind: 'tool_call', status: 'ok', step_no: 1, tool_id: 'knowledge_search',
    activity_label: 'tra cứu tài liệu FIXTURE', reasoning_requested: false, started_at: at(minute), ...extra,
  } as RunActivityItem);
  const label = (entry: TimelineEntry) => entry.kind === 'message' ? entry.message.message_id
    : entry.kind === 'task' ? `task:${entry.thread.thread_id}`
    : entry.kind === 'trace' ? `trace:${entry.item.step_id}`
    : entry.kind === 'result' ? `result:${entry.thread.thread_id}`
    : entry.kind === 'plan' ? `plan:${entry.revision ?? '-'}` : entry.kind;
  const user = message('u1', 1, { author_ref: USER, request_id: 'req-1', run_id: null });
  const version = (revision: number, minute: number, steps: string[]) => ({
    revision, title: 'FIXTURE', scope: '', assumptions: [], open_questions: [], edited: false, approval: 'auto' as const,
    diff: null, removed_steps: [], created_at: at(minute),
    steps: steps.map((id, index) => ({ step_id: id, number: index + 1, title: id, agent_ref: 'stock-analyst',
      expected_output: '', status: 'pending' as const, attempts: 0, thread_ids: [] })) });
  const plan = (extra: Partial<PlanView> = {}) => ({
    run_id: 'run-1', agent_ref: AGENT, plan_id: 'run-1:plan', status: 'approved', pending: null, pending_decision: null,
    decisions: [], updated_at: at(9), approved: version(2, 6, ['a', 'c']), history: [version(1, 2, ['a', 'b'])], ...extra,
  } as PlanView);

  it('mỗi việc của agent gốc một mục theo giờ; câu tiến độ đứng riêng; không có lượt model / việc của run con', () => {
    const history = [user, message('msg:run-1:progress:1', 2, { kind: 'progress', request_id: 'req-1' }),
      message('msg:run-1:progress:4', 4, { kind: 'progress', request_id: 'req-1' }),
      message('msg:run-1:final', 7, { kind: 'result', request_id: 'req-1' })];
    const activity = { 'run-1': [item('skill', 2, { tool_id: 'skill_load', activity_label: 'đọc kỹ năng FIXTURE' }),
      item('step-1', 3, { kind: 'model_step', tool_id: null }), item('docs', 5),
      item('child', 5, { run_id: 'run-2' }), item('code', 6, { kind: 'sandbox_exec', tool_id: null })] };
    const { entries } = buildConversationTimeline(history, [REQUEST], { 'run-1': { ...ROOT, status: 'succeeded' } as RunView },
      [], undefined, { activity });
    expect(entries.map(label)).toEqual(['u1', 'msg:run-1:progress:1', 'trace:skill', 'msg:run-1:progress:4', 'trace:docs',
      'trace:code', 'msg:run-1:final', 'activity', 'notices']);
  });

  it('sửa đổi 12/10/2026 — groupTraces: việc liền nhau của run gốc là một mục; câu tiến độ, câu trả lời ngắt nhóm', () => {
    const history = [user, message('msg:run-1:progress:1', 2, { kind: 'progress', request_id: 'req-1' }),
      message('msg:run-1:progress:4', 4, { kind: 'progress', request_id: 'req-1' }),
      message('msg:run-1:final', 7, { kind: 'result', request_id: 'req-1' })];
    const activity = { 'run-1': [item('skill', 2, { tool_id: 'skill_load' }), item('skill-2', 2, { tool_id: 'skill_load' }),
      item('docs', 5), item('code', 6, { kind: 'sandbox_exec', tool_id: null }), item('late', 8)] };
    const { entries } = buildConversationTimeline(history, [REQUEST], { 'run-1': { ...ROOT, status: 'succeeded' } as RunView },
      [], undefined, { activity });
    const grouped = groupTraces(entries);
    const name = (entry: TimelineEntry) => entry.kind === 'traces'
      ? `${entry.key}=${entry.items.map((step) => step.step_id).join('+')}` : label(entry);
    expect(grouped.map(name)).toEqual(['u1', 'msg:run-1:progress:1', 'traces-skill=skill+skill-2', 'msg:run-1:progress:4',
      'traces-docs=docs+code', 'msg:run-1:final', 'activity', 'traces-late=late', 'notices']);
  });

  it('groupTraces: run khác ngắt nhóm; dòng lượt (không đứng tại chỗ) không ngắt nhóm và đi sau nhóm', () => {
    const trace = (id: string, runId = 'run-1') => ({ kind: 'trace', key: `trace-${id}`, time: at(1),
      run: { ...ROOT, run_id: runId }, request: REQUEST, item: item(id, 1, { run_id: runId }) }) as TimelineEntry;
    const activity = { kind: 'activity', key: 'activity-run-1-0', time: at(1), run: ROOT, request: REQUEST } as TimelineEntry;
    const grouped = groupTraces([trace('a'), activity, trace('b'), trace('c', 'run-9'), trace('d', 'run-9')]);
    expect(grouped.map((entry) => entry.kind === 'traces' ? entry.items.map((step) => step.step_id).join('+') : entry.kind))
      .toEqual(['a+b', 'activity', 'c+d']);
  });

  it('bản sửa kế hoạch là mục mới tại lúc gọi tool; việc xảy ra giữa hai bản (con xong, câu lý do) đứng giữa; tin phiếu đã duyệt ẩn', () => {
    const planned = { ...ROOT, status: 'succeeded', has_plan: true } as RunView;
    const decided = { proposal_id: 'run-1:plan', proposal_revision: 1, choice: 'approve' as const, actor_ref: USER,
      decided_at: at(2) };
    const history = [user,
      message('msg:run-1:proposal:run-1:plan:1', 2, { kind: 'approval', request_id: 'req-1', decision: decided }),
      message('msg:run-1:progress:5', 5, { kind: 'progress', request_id: 'req-1', text: 'Mốc 06:00 là ranh giới ca.' }),
      message('msg:run-1:final', 8, { kind: 'result', request_id: 'req-1' })];
    const threads = [thread('a', { status: 'done', updated_at: at(4), plan_step: { step_id: 'a', number: 1, title: 'a' } })];
    const { entries } = buildConversationTimeline(history, [REQUEST], { 'run-1': planned }, threads, undefined,
      { activity: {}, plans: { 'run-1': plan() } });
    expect(entries.map(label)).toEqual(['u1', 'plan:1', 'result:a', 'msg:run-1:progress:5', 'plan:2', 'msg:run-1:final',
      'activity', 'notices']);
  });

  it('Duyệt kế hoạch: bản đang chờ là mục riêng tại tin phiếu mới nhất (tin phiếu đó ẩn); bản bị yêu cầu lập lại còn một dòng', () => {
    const planned = { ...ROOT, status: 'waiting_human', has_plan: true } as RunView;
    const revise = { proposal_id: 'run-1:plan', proposal_revision: 1, choice: 'revise' as const, actor_ref: USER,
      decided_at: at(3) };
    const history = [user,
      message('msg:run-1:proposal:run-1:plan:1', 2, { kind: 'approval', request_id: 'req-1', decision: revise }),
      message('msg:run-1:proposal:run-1:plan:2', 4, { kind: 'approval', request_id: 'req-1' })];
    const pending = { ...version(2, 4, ['a']), approval: null };
    const { entries } = buildConversationTimeline(history, [REQUEST], { 'run-1': planned }, [], undefined,
      { plans: { 'run-1': plan({ status: 'proposed', approved: null, history: [], pending }) } });
    const plans = entries.filter((entry) => entry.kind === 'plan');
    expect(plans.map((entry) => [entry.revision, entry.time])).toEqual([[2, at(4)]]);
    const compact = entries.flatMap((entry) => (entry.kind === 'message' && entry.compactPlan ? [entry.message.message_id] : []));
    expect(compact).toEqual(['msg:run-1:proposal:run-1:plan:1']);
    expect(entries.some((entry) => entry.kind === 'message'
      && entry.message.message_id === 'msg:run-1:proposal:run-1:plan:2')).toBe(false);
  });

  it('planRevisions: bản đã áp dụng cũ trước mới sau, rồi bản đang chờ', () => {
    expect(planRevisions(plan({ pending: { ...version(3, 9, ['a']), approval: null } })))
      .toEqual([{ revision: 1, created_at: at(2), pending: false }, { revision: 2, created_at: at(6), pending: false },
        { revision: 3, created_at: at(9), pending: true }]);
  });
});

describe('groupRows — hàng tin kiểu Slack', () => {
  const item = (key: string, author: string | null, time: string | null, sequence?: number): RowItem<string> =>
    ({ key, author, time, sequence, value: key });
  const shape = (rows: ReturnType<typeof groupRows<string>>) => rows.map((row) => row.kind === 'group'
    ? `${row.author ?? '-'}[${row.items.map((entry) => entry.key).join(',')}]` : row.kind);

  it('gộp mục liền nhau của cùng người trong 5 phút; quá 5 phút, người khác hoặc mục hệ thống thì mở hàng mới', () => {
    const rows = groupRows([
      item('a1', 'agent', at(0)), item('a2', 'agent', at(4)), item('a3', 'agent', at(10)),
      item('u1', USER, at(11)), item('n', null, null), item('u2', USER, at(12)), item('u3', USER, null),
    ]);
    expect(shape(rows)).toEqual(['day', 'agent[a1,a2]', 'agent[a3]', `${USER}[u1]`, '-[n]', `${USER}[u2,u3]`]);
    // Giờ của hàng là giờ của mục đầu.
    expect(rows.flatMap((row) => (row.kind === 'group' ? [row.time] : []))[0]).toBe(at(0));
  });

  it('đổi ngày chèn vạch ngày; "Tin mới" trước tin đầu tiên của người khác chưa đọc (tin của chính mình không tính)', () => {
    const rows = groupRows([
      item('m1', USER, '2026-10-02T08:00:00Z', 1), item('m2', 'agent', '2026-10-03T08:00:00Z', 2),
      item('m3', USER, '2026-10-03T08:01:00Z', 3), item('m4', 'agent', '2026-10-03T08:02:00Z', 4),
    ], { unreadAfter: 1, viewer: USER });
    expect(shape(rows)).toEqual(['day', `${USER}[m1]`, 'day', 'unread', 'agent[m2]', `${USER}[m3]`, 'agent[m4]']);
    // Chưa từng mở (không biết đã đọc tới đâu): không có vạch "Tin mới".
    expect(shape(groupRows([item('m1', 'agent', at(0), 1)], { unreadAfter: null }))).toEqual(['day', 'agent[m1]']);
  });

  it('hội thoại bắt đầu hôm nay: không vạch ngày ở đầu; bắt đầu hôm trước thì vạch hôm trước và hôm nay đều hiện', () => {
    const today = localDay('2026-10-03T08:00:00Z');
    const sameDay = [item('m1', USER, '2026-10-03T08:00:00Z'), item('m2', 'agent', '2026-10-03T08:01:00Z')];
    expect(shape(groupRows(sameDay, { today }))).toEqual([`${USER}[m1]`, 'agent[m2]']);
    const twoDays = [item('m1', USER, '2026-10-02T08:00:00Z'), item('m2', 'agent', '2026-10-03T08:01:00Z')];
    expect(shape(groupRows(twoDays, { today }))).toEqual(['day', `${USER}[m1]`, 'day', 'agent[m2]']);
  });
});
