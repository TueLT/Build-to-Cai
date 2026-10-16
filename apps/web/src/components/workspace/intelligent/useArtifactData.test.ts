import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { errorResponse, jsonResponse, stubFetch } from '../../../test/apiStub';
import { dataStamp, toCardData, useArtifactData, type DataCard } from './useArtifactData';

/**
 * Số liệu làm mới được của thẻ trên workspace (Spec 068 §7.3, §7.5): đọc snapshot khi thẻ hiện, làm mới bằng nút, thẻ Template
 * chưa có snapshot tự làm mới một lần, 429 khoá nút tới hết `retry_after`, lỗi từng nguồn hiện ở `errors`.
 */

const USER: DataCard = { ref: 'user:wg_1', revision: '2', auto: false };
const ORG: DataCard = { ref: 'template:san-sang', revision: 'a'.repeat(64), auto: true };
const VIEW = { data: { readiness: { so_xe_san_sang: 291 } }, data_as_of: '2026-10-14T01:00:00Z', errors: [] };
const FRESH = { data: { readiness: { so_xe_san_sang: 300 } }, data_as_of: '2026-10-14T02:00:00Z', errors: [] };
const DATA_URL = (ref: string) => `/me/artifacts/${encodeURIComponent(ref)}/data`;
const REFRESH_URL = (ref: string) => `/me/artifacts/${encodeURIComponent(ref)}/refresh`;

afterEach(() => { vi.useRealTimers(); });

describe('toCardData / dataStamp', () => {
  it('số liệu rỗng = chưa có số; mốc hiện theo giờ máy HH:MM và DD/MM', () => {
    expect(toCardData({ data: null, data_as_of: null, errors: [] })).toBeNull();
    expect(toCardData({ data: {}, data_as_of: null, errors: [] })).toBeNull();
    expect(toCardData(VIEW)).toEqual({ values: VIEW.data, dataAsOf: VIEW.data_as_of, errors: [] });
    const moment = new Date('2026-10-14T01:05:00Z');
    const pad = (value: number) => String(value).padStart(2, '0');
    expect(dataStamp('2026-10-14T01:05:00Z')).toEqual({
      time: `${pad(moment.getHours())}:${pad(moment.getMinutes())}`, date: `${pad(moment.getDate())}/${pad(moment.getMonth() + 1)}` });
    expect(dataStamp(null)).toBeNull();
    expect(dataStamp('không phải ngày')).toBeNull();
  });
});

describe('useArtifactData', () => {
  it('thẻ cá nhân: đọc snapshot một lần, không tự làm mới', async () => {
    const stub = stubFetch((url) => (url.includes(DATA_URL(USER.ref)) ? jsonResponse(VIEW) : undefined));
    const { result, rerender } = renderHook(({ cards }) => useArtifactData('user-a', cards), { initialProps: { cards: [USER] } });
    await waitFor(() => expect(result.current.stateOf(USER.ref).card).not.toBeNull());
    expect(result.current.stateOf(USER.ref)).toMatchObject({ asOf: VIEW.data_as_of, errors: [], refreshing: false, lockedUntil: null });
    rerender({ cards: [{ ...USER }] });  // cùng revision: không đọc lại
    expect(stub.callsTo(DATA_URL(USER.ref))).toHaveLength(1);
    expect(stub.callsTo('/refresh')).toHaveLength(0);
  });

  it('thẻ Template chưa có snapshot (data null) tự làm mới đúng một lần khi hiện', async () => {
    const stub = stubFetch((url, init) => {
      if (url.includes(REFRESH_URL(ORG.ref)) && init?.method === 'POST') return jsonResponse(FRESH);
      if (url.includes(DATA_URL(ORG.ref))) return jsonResponse({ data: null, data_as_of: null, errors: [] });
      return undefined;
    });
    const { result, rerender } = renderHook(({ cards }) => useArtifactData('user-a', cards), { initialProps: { cards: [ORG] } });
    await waitFor(() => expect(result.current.stateOf(ORG.ref).card?.values).toEqual(FRESH.data));
    expect(stub.callsTo('/refresh')).toHaveLength(1);
    // Thẻ ẩn rồi hiện lại trong phiên: đã làm mới rồi, không lặp.
    rerender({ cards: [] });
    rerender({ cards: [ORG] });
    await waitFor(() => expect(stub.callsTo(DATA_URL(ORG.ref)).length).toBeGreaterThanOrEqual(1));
    expect(stub.callsTo('/refresh')).toHaveLength(1);
  });

  it('thẻ Template đã có snapshot của người xem: không tự làm mới', async () => {
    const stub = stubFetch((url) => (url.includes(DATA_URL(ORG.ref)) ? jsonResponse(VIEW) : undefined));
    const { result } = renderHook(() => useArtifactData('user-a', [ORG]));
    await waitFor(() => expect(result.current.stateOf(ORG.ref).card).not.toBeNull());
    expect(stub.callsTo('/refresh')).toHaveLength(0);
  });

  it('Làm mới theo nút: cập nhật số, mốc và lỗi từng nguồn; lỗi nguồn không làm mất số của nguồn khác', async () => {
    const errors = [{ key: 'ticket', code: 'denied', message: 'x' }];
    stubFetch((url, init) => {
      if (url.includes(REFRESH_URL(USER.ref)) && init?.method === 'POST') return jsonResponse({ ...FRESH, errors });
      if (url.includes(DATA_URL(USER.ref))) return jsonResponse(VIEW);
      return undefined;
    });
    const { result } = renderHook(() => useArtifactData('user-a', [USER]));
    await waitFor(() => expect(result.current.stateOf(USER.ref).card).not.toBeNull());
    const before = result.current.stateOf(USER.ref).card;
    act(() => result.current.refresh(USER.ref));
    await waitFor(() => expect(result.current.stateOf(USER.ref).card?.values).toEqual(FRESH.data));
    const after = result.current.stateOf(USER.ref);
    expect(after.card).not.toBe(before);
    expect(after).toMatchObject({ asOf: FRESH.data_as_of, errors, refreshing: false });
  });

  it('đang làm mới thì icon quay (refreshing) và bấm tiếp không gửi thêm', async () => {
    let finish: (response: Response) => void = () => {};
    const stub = stubFetch(() => jsonResponse(VIEW));
    stub.mock.mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes(REFRESH_URL(USER.ref)) && init?.method === 'POST') return new Promise<Response>((resolve) => { finish = resolve; });
      return Promise.resolve(jsonResponse(VIEW));
    });
    const { result } = renderHook(() => useArtifactData('user-a', [USER]));
    await waitFor(() => expect(result.current.stateOf(USER.ref).card).not.toBeNull());
    act(() => result.current.refresh(USER.ref));
    await waitFor(() => expect(result.current.stateOf(USER.ref).refreshing).toBe(true));
    act(() => result.current.refresh(USER.ref));
    expect(stub.mock.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1);
    await act(async () => { finish(jsonResponse(FRESH)); });
    await waitFor(() => expect(result.current.stateOf(USER.ref).refreshing).toBe(false));
  });

  it('429 refresh_too_soon: giữ số cũ, khoá nút tới hết retry_after rồi mở lại', async () => {
    let posts = 0;
    stubFetch((url, init) => {
      if (url.includes(REFRESH_URL(USER.ref)) && init?.method === 'POST') {
        posts += 1;
        return jsonResponse({ code: 'refresh_too_soon', message: 'x', correlation_id: 'c', retryable: true, retry_after: 2 }, 429);
      }
      if (url.includes(DATA_URL(USER.ref))) return jsonResponse(VIEW);
      return undefined;
    });
    const onError = vi.fn();
    const { result } = renderHook(() => useArtifactData('user-a', [USER], onError));
    await waitFor(() => expect(result.current.stateOf(USER.ref).card).not.toBeNull());
    vi.useFakeTimers({ toFake: ['setTimeout', 'Date'], shouldAdvanceTime: true });
    act(() => result.current.refresh(USER.ref));
    await waitFor(() => expect(result.current.stateOf(USER.ref).lockedUntil).not.toBeNull());
    expect(result.current.stateOf(USER.ref).card?.values).toEqual(VIEW.data);
    expect(onError).not.toHaveBeenCalled();  // 429 không phải lỗi hiện toast: nút chỉ khoá tạm
    act(() => result.current.refresh(USER.ref));
    expect(posts).toBe(1);
    await act(async () => { vi.advanceTimersByTime(2100); });
    await waitFor(() => expect(result.current.stateOf(USER.ref).lockedUntil).toBeNull());
    act(() => result.current.refresh(USER.ref));
    await waitFor(() => expect(posts).toBe(2));
  });

  it('lỗi khác (403, 422…) báo qua onError; tự làm mới thất bại thì im lặng', async () => {
    stubFetch((url, init) => {
      if (url.includes(REFRESH_URL(USER.ref)) && init?.method === 'POST') return errorResponse(422, 'artifact_not_refreshable', 'x');
      if (url.includes(REFRESH_URL(ORG.ref)) && init?.method === 'POST') return errorResponse(503, 'dependency_unavailable', 'x');
      if (url.includes(DATA_URL(ORG.ref))) return jsonResponse({ data: null, data_as_of: null, errors: [] });
      if (url.includes(DATA_URL(USER.ref))) return jsonResponse(VIEW);
      return undefined;
    });
    const onError = vi.fn();
    const { result } = renderHook(() => useArtifactData('user-a', [USER, ORG], onError));
    await waitFor(() => expect(result.current.stateOf(USER.ref).card).not.toBeNull());
    await waitFor(() => expect(result.current.stateOf(ORG.ref).refreshing).toBe(false));
    expect(onError).not.toHaveBeenCalled();  // làm mới tự động thất bại: thẻ chỉ chưa có số
    act(() => result.current.refresh(USER.ref));
    await waitFor(() => expect(onError).toHaveBeenCalledTimes(1));
    expect(onError.mock.calls[0][0]).toMatchObject({ status: 422, code: 'artifact_not_refreshable' });
  });

  it('thẻ dựng lại (revision đổi): snapshot cũ bỏ và đọc lại', async () => {
    let version = 0;
    const stub = stubFetch((url) => {
      if (!url.includes(DATA_URL(USER.ref))) return undefined;
      version += 1;
      return jsonResponse({ ...VIEW, data: { readiness: { so_xe_san_sang: version } } });
    });
    const { result, rerender } = renderHook(({ cards }) => useArtifactData('user-a', cards), { initialProps: { cards: [USER] } });
    await waitFor(() => expect(result.current.stateOf(USER.ref).card?.values).toEqual({ readiness: { so_xe_san_sang: 1 } }));
    rerender({ cards: [{ ...USER, revision: '3' }] });
    expect(result.current.stateOf(USER.ref).card).toBeNull();  // snapshot của revision cũ không dùng cho revision mới
    await waitFor(() => expect(result.current.stateOf(USER.ref).card?.values).toEqual({ readiness: { so_xe_san_sang: 2 } }));
    expect(stub.callsTo(DATA_URL(USER.ref))).toHaveLength(2);
  });
});
