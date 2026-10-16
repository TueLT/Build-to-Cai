import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
  listRequests: vi.fn(), cancelRequest: vi.fn(), cancelWaitingRequest: vi.fn(), pauseRequest: vi.fn(), postMessage: vi.fn(),
}));
vi.mock('../../../api/client', async (original) => ({ ...(await original<object>()), ...api }));

import { abortArtifactRun, askAgain, rebuildPrompt, type PendingRun } from './artifactRuns';

const run = (patch: Partial<PendingRun> = {}): PendingRun => ({
  id: 'run:1', prompt: 'p', agentId: 'a01', conversationId: 'conv_1', askedMessageId: 'msg_1', requestId: 'req_1',
  status: 'running', ...patch,
});
const request = (status: string, patch: object = {}) => ({ items: [{ request_id: 'req_1', status, version: 3, ...patch }] });

describe('huỷ việc dựng thẻ (abortArtifactRun)', () => {
  beforeEach(() => Object.values(api).forEach((fn) => fn.mockReset()));

  it('request còn xếp hàng: hủy request', async () => {
    api.listRequests.mockResolvedValue(request('queued'));
    await abortArtifactRun(run(), 'u1');
    expect(api.cancelRequest).toHaveBeenCalledWith('req_1', 3, { devUser: 'u1' });
    expect(api.pauseRequest).not.toHaveBeenCalled();
  });

  it('agent đang chờ người: hủy cả cây run đang chờ', async () => {
    api.listRequests.mockResolvedValue(request('active'));
    await abortArtifactRun(run({ status: 'needs_you' }), 'u1');
    expect(api.cancelWaitingRequest).toHaveBeenCalledWith('req_1', 3, { devUser: 'u1' });
  });

  it('agent đang chạy: tạm dừng ở điểm an toàn (platform không hủy cứng request đang chạy)', async () => {
    api.listRequests.mockResolvedValue(request('active'));
    await abortArtifactRun(run(), 'u1');
    expect(api.pauseRequest).toHaveBeenCalledWith('req_1', 3, { devUser: 'u1' });
  });

  it('request đã kết thúc, đã tạm dừng, hoặc chưa có request: không gọi gì', async () => {
    api.listRequests.mockResolvedValueOnce(request('finished')).mockResolvedValueOnce(request('active', { pause_state: 'paused' }));
    await abortArtifactRun(run(), 'u1');
    await abortArtifactRun(run(), 'u1');
    await abortArtifactRun(run({ requestId: undefined }), 'u1');
    expect(api.listRequests).toHaveBeenCalledTimes(2);
    expect(api.cancelRequest).not.toHaveBeenCalled();
    expect(api.cancelWaitingRequest).not.toHaveBeenCalled();
    expect(api.pauseRequest).not.toHaveBeenCalled();
  });
});

describe('hỏi lại agent để dựng lại thẻ (askAgain)', () => {
  beforeEach(() => Object.values(api).forEach((fn) => fn.mockReset()));

  it('luôn @ agent (phòng chỉ tạo request cho agent được nhắc) và mở đầu chữ bằng "@<tên>" khi có tên', async () => {
    api.postMessage.mockResolvedValue({ message_id: 'msg_2', request_id: 'req_2', request_ids: ['req_2'] });
    const result = await askAgain('room_1', 'Dựng lại thẻ', 'a01', 'u1', 'A01 Quản lý đội xe');
    const [conversationId, body, options] = api.postMessage.mock.calls[0];
    expect(conversationId).toBe('room_1');
    expect(body.mentions).toEqual(['agent:a01']);
    expect(body.target_agent_id).toBe('a01');
    expect(body.text.startsWith('@A01 Quản lý đội xe Dựng lại thẻ')).toBe(true);
    expect(options).toEqual({ devUser: 'u1' });
    expect(result).toEqual({ conversationId: 'room_1', askedMessageId: 'msg_2', requestId: 'req_2' });
  });

  it('không có tên: chữ giữ nguyên, vẫn @ agent', async () => {
    api.postMessage.mockResolvedValue({ message_id: 'msg_3', request_id: 'req_3' });
    await askAgain('conv_1', 'Dựng lại thẻ', 'a01', 'u1');
    const body = api.postMessage.mock.calls[0][1];
    expect(body.text.startsWith('Dựng lại thẻ')).toBe(true);
    expect(body.mentions).toEqual(['agent:a01']);
  });

  it('backend không tạo request (tin chỉ được lưu): báo lỗi thay vì chờ mãi', async () => {
    api.postMessage.mockResolvedValue({ message_id: 'msg_4', request_id: null, request_ids: [] });
    await expect(askAgain('room_1', 'Dựng lại thẻ', 'a01', 'u1')).rejects.toThrow();
  });
});

describe('câu "Dựng lại" giữ bố cục (rebuildPrompt, Spec 068 §8.4)', () => {
  it('kèm file_id của file thẻ version hiện hành, dặn đọc thẻ cũ bằng files_read, giữ bố cục, chỉ thay số liệu', () => {
    const text = rebuildPrompt({ title: 'Sẵn sàng đội xe', fileId: 'cf_42' });
    expect(text).toContain('Dựng lại artifact “Sẵn sàng đội xe” với số liệu mới nhất.');
    expect(text).toContain('files_read (file_id cf_42)');
    expect(text).toContain('giữ nguyên bố cục, các phần và cách trình bày; chỉ thay số liệu');
  });

  it('thẻ có artifact_key: nêu đúng key để agent gọi lại artifact_render; chưa biết key thì dặn lấy ở dòng đầu file', () => {
    const known = rebuildPrompt({ title: 'Dashboard', fileId: 'cf_1', artifactKey: 'dashboard-doi-xe' });
    expect(known).toContain('“dashboard-doi-xe”');
    expect(known).toContain('gọi lại artifact_render với đúng artifact_key đó');
    expect(known).not.toContain('dòng đầu');
    const unknown = rebuildPrompt({ title: 'Dashboard', fileId: 'cf_1' });
    expect(unknown).toContain('Nếu dòng đầu của file artifact có artifact_key, gọi lại artifact_render với đúng artifact_key đó');
  });

  it('giữ câu người dùng gõ lúc tạo thẻ làm ngữ cảnh; file nguồn đã mất thì dựng như câu cũ (không file_id)', () => {
    expect(rebuildPrompt({ title: 'T', fileId: 'cf_1', prompt: '  Tồn kho theo kho  ' })).toContain('Yêu cầu ban đầu của artifact: “Tồn kho theo kho”.');
    expect(rebuildPrompt({ title: 'T', fileId: 'cf_1', prompt: '   ' })).not.toContain('Yêu cầu ban đầu');
    const noFile = rebuildPrompt({ title: 'T', fileId: null, prompt: 'p' });
    expect(noFile.startsWith('Dựng lại artifact “T” với số liệu mới nhất.')).toBe(true);
    expect(noFile).not.toContain('file_id');
    expect(noFile).not.toContain('artifact_key');
  });
});
