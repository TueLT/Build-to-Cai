/**
 * DỮ LIỆU MÔ PHỎNG: người dùng giao việc cho coordinator, coordinator giao tiếp cho hai specialist
 * (SharePoint lấy số liệu, KB lấy định nghĩa/bằng chứng), tổng hợp rồi chờ human approval.
 *
 * Chỉ dùng để xem lại UI (route /mock/delegation). Mọi object dùng đúng type của contract
 * (Message, RequestView, RunView) nên ConversationView render như dữ liệu API thật.
 * Số liệu, nguồn và nhận định đều là minh họa, KHÔNG phải sự kiện hay số liệu thật.
 */

import type { ConversationView, Message, RequestView, RunView } from '../api/client';

type SourceRef = Message['source_refs'][number];

export interface MockFrame {
  /** Thời gian chờ (ms) trước khi áp frame này, tính từ frame trước. */
  delayMs: number;
  /** Nhãn bước hiển thị trên thanh điều khiển mô phỏng. */
  label: string;
  history: Message[];
  requests: RequestView[];
  runs: Record<string, RunView>;
  polling: boolean;
  /** Frame dừng lại chờ người dùng bấm duyệt, không tự chạy tiếp. */
  awaitApproval?: boolean;
}

export const MOCK_IDS = {
  conversation: 'mock-conv-0001',
  request: 'mock-req-0001',
  rootRun: 'mock-run-coordinator-01',
  sharepointRun: 'mock-run-sharepoint-01',
  kbRun: 'mock-run-kb-01',
  proposal: 'mock-proposal-0001',
  waitApproval: 'mock-wait-approval-01',
} as const;

/** Skill mô phỏng cho menu "/"; catalog skill thật hiện còn trống. */
export const MOCK_AGENT_SKILLS: Record<string, string[]> = {
  'agent-coordinator': [
    'dieu-tra-bien-dong-chi-so',
    'tong-hop-bao-cao',
    'de-xuat-ban-giao-nhan-luc',
    'tach-viec-cho-specialist',
  ],
};

export const MOCK_DEFAULT_PROMPT =
  'Điều tra vì sao số tài xế GSM không hoạt động ở Hà Nội tăng trong tuần qua, ' +
  'tổng hợp bằng chứng và đề xuất bàn giao cho phòng nhân lực nếu cần.';

const BASE_TIME = Date.parse('2026-09-25T09:00:00+07:00');
const at = (seconds: number) => new Date(BASE_TIME + seconds * 1000).toISOString();

export const mockConversation: ConversationView = {
  conversation_id: MOCK_IDS.conversation,
  created_at: at(0),
  target_agent_id: 'agent-coordinator',
  version: 1,
};

const sharepointSource: SourceRef = {
  source_id: 'mock-sp-gsm-driver-activity-w38',
  provider: 'sharepoint',
  locator: { site_id: 'mock-site-ops', drive_id: 'mock-drive-reports', item_id: 'mock-item-w38' },
  connection_ref: 'mock-conn-sharepoint',
  access_ref: 'mock-access-ops',
  citation_ref: 'mock-cite-sp-01',
  content_hash: 'mockhash-sp-01',
  source_version: 'v1',
  synthetic: true,
};

const kbDefinitionSource: SourceRef = {
  source_id: 'mock-kb-dinh-nghia-khong-hoat-dong',
  provider: 'sharepoint',
  locator: { site_id: 'mock-site-kb', drive_id: 'mock-drive-kb', item_id: 'mock-item-def' },
  connection_ref: 'mock-conn-kb',
  access_ref: 'mock-access-kb',
  citation_ref: 'mock-cite-kb-01',
  content_hash: 'mockhash-kb-01',
  source_version: 'v3',
  synthetic: true,
};

const kbWeatherSource: SourceRef = {
  ...kbDefinitionSource,
  source_id: 'mock-kb-ghi-chu-thoi-tiet-w38',
  locator: { site_id: 'mock-site-kb', drive_id: 'mock-drive-kb', item_id: 'mock-item-weather' },
  citation_ref: 'mock-cite-kb-02',
  content_hash: 'mockhash-kb-02',
  source_version: 'v1',
};

function userMessage(author: string, text: string): Message {
  return {
    message_id: 'mock-msg-user-01',
    conversation_id: MOCK_IDS.conversation,
    author_ref: author,
    request_id: MOCK_IDS.request,
    run_id: null,
    sequence: 1,
    created_at: at(0),
    source_refs: [],
    text,
  };
}

const sharepointMessage: Message = {
  message_id: 'mock-msg-sharepoint-01',
  conversation_id: MOCK_IDS.conversation,
  author_ref: 'agent-sharepoint-specialist',
  request_id: MOCK_IDS.request,
  run_id: MOCK_IDS.sharepointRun,
  sequence: 2,
  created_at: at(7),
  source_refs: [sharepointSource],
  text:
    'Số liệu mô phỏng tuần 38 (Hà Nội): 1.240 tài xế ở trạng thái "không hoạt động", ' +
    'tăng 18% so với tuần 37 (1.050). Tăng tập trung vào 2 ngày 17–18/09. ' +
    'Bảng chỉ ghi nhận trạng thái không hoạt động, không có trường nghỉ việc.',
};

const kbMessage: Message = {
  message_id: 'mock-msg-kb-01',
  conversation_id: MOCK_IDS.conversation,
  author_ref: 'agent-kb-specialist',
  request_id: MOCK_IDS.request,
  run_id: MOCK_IDS.kbRun,
  sequence: 3,
  created_at: at(9),
  source_refs: [kbDefinitionSource, kbWeatherSource],
  text:
    'Định nghĩa (mô phỏng): "không hoạt động" = không nhận chuyến trong 7 ngày liên tiếp; ' +
    'khác với "nghỉ việc" (đã chấm dứt hợp đồng) và "nghỉ làm" (tạm nghỉ có đăng ký). ' +
    'Ghi chú vận hành mô phỏng có nhắc mưa lớn ngày 17–18/09 nhưng chưa có số liệu liên kết trực tiếp.',
};

const coordinatorConclusion: Message = {
  message_id: 'mock-msg-coordinator-final',
  conversation_id: MOCK_IDS.conversation,
  author_ref: 'agent-coordinator',
  request_id: MOCK_IDS.request,
  run_id: MOCK_IDS.rootRun,
  sequence: 4,
  created_at: at(20),
  source_refs: [sharepointSource, kbDefinitionSource],
  text:
    'Quan sát: số tài xế không hoạt động tuần 38 tăng 18% (1.240 so với 1.050), tập trung ngày 17–18/09. ' +
    'Đây là trạng thái không hoạt động, không phải số người nghỉ việc.\n' +
    'Giả thuyết (cần xác minh): mưa lớn 17–18/09 có thể là nguyên nhân; cần đối chiếu số chuyến theo giờ mưa.\n' +
    'Giới hạn: chưa có dữ liệu nghỉ việc chính thức.\n' +
    'Đã tạo task bàn giao cho user-nhan-luc để liên hệ nhóm tài xế bị ảnh hưởng.',
};

function run(id: string, agent: string, status: RunView['status'], extra: Partial<RunView> = {}): RunView {
  return {
    run_id: id,
    agent_ref: agent,
    status,
    child_refs: [],
    output_refs: [],
    version: 1,
    config_version: 'mockcfg-' + agent.replace('agent-', '').slice(0, 8),
    agent_config_revision: 1,
    ...extra,
  };
}

function request(status: string, runId: string | null): RequestView {
  return {
    request_id: MOCK_IDS.request,
    conversation_id: MOCK_IDS.conversation,
    requester_id: 'user-van-hanh',
    target_agent_id: 'agent-coordinator',
    enqueue_sequence: 1,
    run_id: runId,
    status,
    version: 1,
  };
}

const children = [MOCK_IDS.sharepointRun, MOCK_IDS.kbRun];

function runsOf(...items: RunView[]): Record<string, RunView> {
  return Object.fromEntries(items.map(item => [item.run_id, item]));
}

/** Frame đến trước khi duyệt; frame cuối dừng ở waiting_human/approval. */
export function buildMockFrames(author: string, prompt: string = MOCK_DEFAULT_PROMPT): MockFrame[] {
  const user = userMessage(author, prompt);
  const R = MOCK_IDS;
  return [
    {
      delayMs: 0, label: 'Người dùng giao việc', polling: true,
      history: [user], requests: [request('queued', null)], runs: {},
    },
    {
      delayMs: 1200, label: 'Coordinator nhận việc', polling: true,
      history: [user], requests: [request('running', R.rootRun)],
      runs: runsOf(run(R.rootRun, 'agent-coordinator', 'running')),
    },
    {
      delayMs: 1800, label: 'Coordinator giao việc cho 2 specialist', polling: true,
      history: [user], requests: [request('running', R.rootRun)],
      runs: runsOf(
        run(R.rootRun, 'agent-coordinator', 'waiting_children', { child_refs: children }),
        run(R.sharepointRun, 'agent-sharepoint-specialist', 'queued'),
        run(R.kbRun, 'agent-kb-specialist', 'queued'),
      ),
    },
    {
      delayMs: 1200, label: 'SharePoint specialist lấy số liệu', polling: true,
      history: [user], requests: [request('running', R.rootRun)],
      runs: runsOf(
        run(R.rootRun, 'agent-coordinator', 'waiting_children', { child_refs: children }),
        run(R.sharepointRun, 'agent-sharepoint-specialist', 'running'),
        run(R.kbRun, 'agent-kb-specialist', 'queued'),
      ),
    },
    {
      delayMs: 1200, label: 'KB specialist tìm định nghĩa và bằng chứng', polling: true,
      history: [user], requests: [request('running', R.rootRun)],
      runs: runsOf(
        run(R.rootRun, 'agent-coordinator', 'waiting_children', { child_refs: children }),
        run(R.sharepointRun, 'agent-sharepoint-specialist', 'running'),
        run(R.kbRun, 'agent-kb-specialist', 'running'),
      ),
    },
    {
      delayMs: 2500, label: 'SharePoint specialist xong', polling: true,
      history: [user, sharepointMessage], requests: [request('running', R.rootRun)],
      runs: runsOf(
        run(R.rootRun, 'agent-coordinator', 'waiting_children', { child_refs: children }),
        run(R.sharepointRun, 'agent-sharepoint-specialist', 'succeeded', { output_refs: ['gsm-tai-xe-khong-hoat-dong-w38.xlsx'] }),
        run(R.kbRun, 'agent-kb-specialist', 'running'),
      ),
    },
    {
      delayMs: 3000, label: 'KB specialist xong', polling: true,
      history: [user, sharepointMessage, kbMessage], requests: [request('running', R.rootRun)],
      runs: runsOf(
        run(R.rootRun, 'agent-coordinator', 'waiting_children', { child_refs: children }),
        run(R.sharepointRun, 'agent-sharepoint-specialist', 'succeeded', { output_refs: ['gsm-tai-xe-khong-hoat-dong-w38.xlsx'] }),
        run(R.kbRun, 'agent-kb-specialist', 'succeeded', { output_refs: ['dinh-nghia-trang-thai-tai-xe.md'] }),
      ),
    },
    {
      delayMs: 1500, label: 'Coordinator tổng hợp report', polling: true,
      history: [user, sharepointMessage, kbMessage], requests: [request('running', R.rootRun)],
      runs: runsOf(
        run(R.rootRun, 'agent-coordinator', 'running', { child_refs: children, version: 2 }),
        run(R.sharepointRun, 'agent-sharepoint-specialist', 'succeeded', { output_refs: ['gsm-tai-xe-khong-hoat-dong-w38.xlsx'] }),
        run(R.kbRun, 'agent-kb-specialist', 'succeeded', { output_refs: ['dinh-nghia-trang-thai-tai-xe.md'] }),
      ),
    },
    {
      delayMs: 2500, label: 'Chờ human duyệt bàn giao cho nhân lực', polling: false, awaitApproval: true,
      history: [user, sharepointMessage, kbMessage], requests: [request('running', R.rootRun)],
      runs: runsOf(
        run(R.rootRun, 'agent-coordinator', 'waiting_human', {
          child_refs: children, version: 3,
          wait_reason: 'approval', wait_id: R.waitApproval, wait_revision: 1, proposal_id: R.proposal,
        }),
        run(R.sharepointRun, 'agent-sharepoint-specialist', 'succeeded', { output_refs: ['gsm-tai-xe-khong-hoat-dong-w38.xlsx'] }),
        run(R.kbRun, 'agent-kb-specialist', 'succeeded', { output_refs: ['dinh-nghia-trang-thai-tai-xe.md'] }),
      ),
    },
  ];
}

/** Frame sau khi người dùng bấm duyệt. */
export function buildMockApprovedFrames(author: string, prompt: string = MOCK_DEFAULT_PROMPT): MockFrame[] {
  const user = userMessage(author, prompt);
  const R = MOCK_IDS;
  const doneChildren = [
    run(R.sharepointRun, 'agent-sharepoint-specialist', 'succeeded', { output_refs: ['gsm-tai-xe-khong-hoat-dong-w38.xlsx'] }),
    run(R.kbRun, 'agent-kb-specialist', 'succeeded', { output_refs: ['dinh-nghia-trang-thai-tai-xe.md'] }),
  ];
  return [
    {
      delayMs: 0, label: 'Đã duyệt — coordinator tạo handoff', polling: true,
      history: [user, sharepointMessage, kbMessage], requests: [request('running', R.rootRun)],
      runs: runsOf(run(R.rootRun, 'agent-coordinator', 'running', { child_refs: children, version: 4 }), ...doneChildren),
    },
    {
      delayMs: 2000, label: 'Hoàn tất', polling: false,
      history: [user, sharepointMessage, kbMessage, coordinatorConclusion],
      requests: [request('completed', R.rootRun)],
      runs: runsOf(
        run(R.rootRun, 'agent-coordinator', 'succeeded', {
          child_refs: children, version: 5, output_refs: ['bao-cao-dieu-tra-gsm-w38.md', 'handoff-nhan-luc-0001.json'],
        }),
        ...doneChildren,
      ),
    },
  ];
}
