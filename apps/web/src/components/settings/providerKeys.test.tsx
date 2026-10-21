import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderWithToaster } from '../../test/renderWithToaster';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { ProviderKeySettings } from './ProviderKeySettings';
import { ModelSelect } from '../workspace/AgentFormParts';

/** Dữ liệu tổng hợp theo contract `/api/v1/settings/provider-keys` (Spec 121); khóa là chuỗi test, không phải khóa thật. */
const ADMIN = 'user-sample-admin';
const T0 = '2026-10-21T08:00:00Z';
const NONE = { configured: false, status: 'not_configured', last4: null, validated_at: null, last_error: null,
  updated_by: null, updated_at: null };
const EMPTY = { items: [
  { provider: 'openai', label: 'OpenAI', platform_key: true, ...NONE },
  { provider: 'anthropic', label: 'Anthropic', platform_key: false, ...NONE },
] };
const SAVED = { items: [
  EMPTY.items[0],
  { ...EMPTY.items[1], configured: true, status: 'active', last4: '7f3a', validated_at: T0, updated_by: ADMIN, updated_at: T0 },
] };

afterEach(() => vi.unstubAllGlobals());

function card(name: string) {
  return screen.getByRole('article', { name });
}

describe('ProviderKeySettings (Spec 121)', () => {
  it('lưu khóa sau khi server kiểm, xóa ô nhập và chỉ hiện 4 ký tự cuối', async () => {
    const stub = stubFetch((url, init) => {
      if (!url.includes('/api/v1/settings/provider-keys')) return undefined;
      if (init?.method === 'PUT') return jsonResponse(SAVED);
      return jsonResponse(EMPTY);
    });
    renderWithToaster(<ProviderKeySettings devUser={ADMIN} />);
    const anthropic = await screen.findByRole('article', { name: 'Anthropic' });
    expect(within(anthropic).getByText('Chưa có khóa')).toBeTruthy();
    expect(within(card('OpenAI')).getByText('Dùng khóa của nền tảng')).toBeTruthy();

    const input = within(anthropic).getByLabelText('Khóa API Anthropic') as HTMLInputElement;
    expect(input.type).toBe('password');
    fireEvent.change(input, { target: { value: ' sk-ant-test-0000-7f3a ' } });
    fireEvent.click(within(anthropic).getByRole('button', { name: 'Lưu và kiểm tra' }));

    expect(await screen.findByText('Đã lưu khóa Anthropic ··7f3a.')).toBeTruthy();
    const [put] = stub.callsTo('/settings/provider-keys/anthropic');
    expect(put.method).toBe('PUT');
    expect(put.body).toEqual({ api_key: 'sk-ant-test-0000-7f3a' });
    expect(put.headers['Idempotency-Key']).toBeTruthy();
    expect(within(card('Anthropic')).getByText('Khóa của tổ chức ··7f3a')).toBeTruthy();
    expect((within(card('Anthropic')).getByLabelText('Thay bằng khóa API Anthropic mới') as HTMLInputElement).value).toBe('');
    expect(document.body.textContent).not.toContain('sk-ant-test-0000-7f3a');
  });

  it('báo lý do khi nhà cung cấp từ chối khóa và không giữ khóa trong ô nhập', async () => {
    stubFetch((url, init) => {
      if (!url.includes('/api/v1/settings/provider-keys')) return undefined;
      if (init?.method === 'PUT') return errorResponse(422, 'provider_key_invalid', 'Anthropic từ chối khóa này.');
      return jsonResponse(EMPTY);
    });
    renderWithToaster(<ProviderKeySettings devUser={ADMIN} />);
    const anthropic = await screen.findByRole('article', { name: 'Anthropic' });
    const input = within(anthropic).getByLabelText('Khóa API Anthropic') as HTMLInputElement;
    fireEvent.change(input, { target: { value: 'sk-ant-wrong-0000-0000' } });
    fireEvent.click(within(anthropic).getByRole('button', { name: 'Lưu và kiểm tra' }));
    expect(await within(anthropic).findByText(/Anthropic từ chối khóa này. Kiểm tra lại khóa/)).toBeTruthy();
    expect(input.value).toBe('');
    expect(input.getAttribute('aria-invalid')).toBe('true');
  });

  it('gỡ khóa sau khi xác nhận và nói model nào sẽ tắt', async () => {
    const stub = stubFetch((url, init) => {
      if (!url.includes('/api/v1/settings/provider-keys')) return undefined;
      if (init?.method === 'DELETE') return jsonResponse(EMPTY);
      return jsonResponse(SAVED);
    });
    renderWithToaster(<ProviderKeySettings devUser={ADMIN} />);
    const anthropic = await screen.findByRole('article', { name: 'Anthropic' });
    fireEvent.click(within(anthropic).getByRole('button', { name: 'Gỡ khóa' }));
    const dialog = await screen.findByRole('dialog', { name: 'Gỡ khóa Anthropic?' });
    expect(within(dialog).getByText(/model Anthropic sẽ không dùng được/)).toBeTruthy();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Gỡ khóa' }));
    await waitFor(() => expect(within(card('Anthropic')).getByText('Chưa có khóa')).toBeTruthy());
    expect(stub.callsTo('/settings/provider-keys/anthropic').map((call) => call.method)).toEqual(['DELETE']);
  });

  it('khóa bị từ chối lúc chạy hiện lỗi của nhà cung cấp', async () => {
    stubFetch((url) => url.includes('/api/v1/settings/provider-keys') ? jsonResponse({ items: [
      EMPTY.items[0],
      { ...SAVED.items[1], status: 'invalid', last_error: 'AuthenticationError (HTTP 401)' },
    ] }) : undefined);
    renderWithToaster(<ProviderKeySettings devUser={ADMIN} />);
    const anthropic = await screen.findByRole('article', { name: 'Anthropic' });
    expect(within(anthropic).getByText('Khóa bị từ chối ··7f3a')).toBeTruthy();
    expect(within(anthropic).getByText('AuthenticationError (HTTP 401)')).toBeTruthy();
  });
});

describe('ModelSelect (Spec 121 §5)', () => {
  it('khóa model org chưa gọi được, giữ model đang dùng', async () => {
    const onChange = vi.fn();
    renderWithToaster(<ModelSelect catalog={['model-specialist', 'model-claude-sonnet']} value="model-specialist"
      labels={{ 'model-specialist': 'gpt-5.6-luna', 'model-claude-sonnet': 'claude-sonnet-5-5' }}
      unavailable={{ 'model-claude-sonnet': 'provider_not_configured' }} onChange={onChange} />);
    fireEvent.click(screen.getByRole('button', { name: /^Model/ }));
    const option = await screen.findByRole('option', { name: /claude-sonnet-5-5/ });
    expect(option.getAttribute('aria-disabled')).toBe('true');
    expect(within(option).getByText('Cần khóa API (Cài đặt › Nhà cung cấp model)')).toBeTruthy();
    fireEvent.click(option);
    expect(onChange).not.toHaveBeenCalled();
  });
});
