import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
  listRequests: vi.fn(), cancelRequest: vi.fn(), cancelWaitingRequest: vi.fn(), pauseRequest: vi.fn(),
}));
vi.mock('../../../api/client', async (original) => ({ ...(await original<object>()), ...api }));

import { abortWidgetRun, type PendingRun } from './widgetRuns';

const run = (patch: Partial<PendingRun> = {}): PendingRun => ({
  id: 'run:1', prompt: 'p', agentId: 'a01', conversationId: 'conv_1', askedMessageId: 'msg_1', requestId: 'req_1',
  status: 'running', ...patch,
});
const request = (status: string, patch: object = {}) => ({ items: [{ request_id: 'req_1', status, version: 3, ...patch }] });

describe('huỷ việc dựng thẻ (abortWidgetRun)', () => {
  beforeEach(() => Object.values(api).forEach((fn) => fn.mockReset()));

  it('request còn xếp hàng: hủy request', async () => {
    api.listRequests.mockResolvedValue(request('queued'));
    await abortWidgetRun(run(), 'u1');
    expect(api.cancelRequest).toHaveBeenCalledWith('req_1', 3, { devUser: 'u1' });
    expect(api.pauseRequest).not.toHaveBeenCalled();
  });

  it('agent đang chờ người: hủy cả cây run đang chờ', async () => {
    api.listRequests.mockResolvedValue(request('active'));
    await abortWidgetRun(run({ status: 'needs_you' }), 'u1');
    expect(api.cancelWaitingRequest).toHaveBeenCalledWith('req_1', 3, { devUser: 'u1' });
  });

  it('agent đang chạy: tạm dừng ở điểm an toàn (platform không hủy cứng request đang chạy)', async () => {
    api.listRequests.mockResolvedValue(request('active'));
    await abortWidgetRun(run(), 'u1');
    expect(api.pauseRequest).toHaveBeenCalledWith('req_1', 3, { devUser: 'u1' });
  });

  it('request đã kết thúc, đã tạm dừng, hoặc chưa có request: không gọi gì', async () => {
    api.listRequests.mockResolvedValueOnce(request('finished')).mockResolvedValueOnce(request('active', { pause_state: 'paused' }));
    await abortWidgetRun(run(), 'u1');
    await abortWidgetRun(run(), 'u1');
    await abortWidgetRun(run({ requestId: undefined }), 'u1');
    expect(api.listRequests).toHaveBeenCalledTimes(2);
    expect(api.cancelRequest).not.toHaveBeenCalled();
    expect(api.cancelWaitingRequest).not.toHaveBeenCalled();
    expect(api.pauseRequest).not.toHaveBeenCalled();
  });
});
