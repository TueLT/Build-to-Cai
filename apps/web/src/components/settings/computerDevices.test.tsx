import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { ApprovalView, ComputerDeviceView, ComputerStepView } from '../../api/client';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { MANAGER, WithDirectory } from '../../test/fixtures';
import { ApprovalPanel } from '../workspace/ApprovalPanel';
import { ComputerDeviceChip } from '../workspace/computer/ComputerDeviceChip';
import { ComputerDevices } from './ComputerDevices';
import { draftDevice, setDraftDevice } from '../../api/computerDeviceDraft';

const DEVICE_ID = `cd_${'d'.repeat(32)}`;
const NEW_DEVICE_ID = `cd_${'e'.repeat(32)}`;
const NOW = new Date().toISOString();

function device(overrides: Partial<ComputerDeviceView> = {}): ComputerDeviceView {
  return {
    device_id: DEVICE_ID, principal_id: MANAGER, name: 'Laptop của An', platform: 'windows-amd64', helper_version: '1',
    status: 'active', online: true, connected_at: NOW, last_seen_at: NOW, created_at: NOW, revoked_at: null, ...overrides,
  };
}

describe('ComputerDevices (Cài đặt › Máy tính của bạn)', () => {
  it('pairs a computer with a one-time code and the two helper commands, then sees it connect', async () => {
    let items = [device()];
    const api = stubFetch((url, init) => {
      if (url.endsWith('/computer/devices/pairings')) {
        return jsonResponse({ code: 'ABCD-EFGH', expires_at: new Date(Date.now() + 600_000).toISOString() });
      }
      if (url.includes('/computer/devices') && (init?.method ?? 'GET') === 'GET') return jsonResponse({ items });
      return undefined;
    });
    render(<ComputerDevices devUser={MANAGER} />);
    const row = await screen.findByTestId('computer-device');
    expect(row).toHaveTextContent('Laptop của An');
    expect(row).toHaveTextContent('Windows · Đang bật');
    expect(within(row).getByText('Bật')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('computer-device-connect'));
    const dialog = await screen.findByTestId('computer-device-pairing');
    expect(dialog).toHaveTextContent(`python cai-helper.pyz pair --server ${window.location.origin} --code ABCD-EFGH`);
    expect(dialog).toHaveTextContent('python cai-helper.pyz run');
    expect(screen.getByTestId('computer-pairing-code')).toHaveTextContent('Mã ABCD-EFGH dùng được một lần');
    expect(api.callsTo('/computer/devices/pairings')[0].method).toBe('POST');

    items = [device(), device({ device_id: NEW_DEVICE_ID, name: 'PC văn phòng', platform: 'macos-arm64', online: false })];
    await waitFor(() => expect(screen.queryByTestId('computer-device-pairing')).not.toBeInTheDocument(), { timeout: 5000 });
    expect(await screen.findByText('PC văn phòng')).toBeInTheDocument();
  });

  it('shows the always-allowed sites of a computer, removes one and disconnects the computer', async () => {
    let sites = [{ site: 'shop.example', created_at: NOW }, { site: 'news.example', created_at: NOW }];
    const api = stubFetch((url, init) => {
      const method = init?.method ?? 'GET';
      if (url.endsWith(`/devices/${DEVICE_ID}/sites/shop.example`) && method === 'DELETE') {
        sites = sites.filter((item) => item.site !== 'shop.example');
        return jsonResponse({ site: 'shop.example', removed: true, items: sites });
      }
      if (url.endsWith(`/devices/${DEVICE_ID}/sites`)) return jsonResponse({ items: sites });
      if (url.endsWith(`/devices/${DEVICE_ID}`) && method === 'DELETE') {
        return jsonResponse({ device_id: DEVICE_ID, revoked: true });
      }
      if (url.includes('/computer/devices')) return jsonResponse({ items: [device({ online: false, last_seen_at: null })] });
      return undefined;
    });
    render(<ComputerDevices devUser={MANAGER} />);
    const row = await screen.findByTestId('computer-device');
    expect(row).toHaveTextContent('Chưa chạy helper');
    fireEvent.click(within(row).getByRole('button', { name: /Site/ }));
    const list = await screen.findByTestId('computer-device-sites');
    expect(await within(list).findByText('shop.example')).toBeInTheDocument();
    fireEvent.click(within(list).getByRole('button', { name: 'Bỏ shop.example' }));
    await waitFor(() => expect(within(list).queryByText('shop.example')).not.toBeInTheDocument());
    expect(within(list).getByText('news.example')).toBeInTheDocument();

    fireEvent.click(within(row).getByRole('button', { name: 'Ngắt Laptop của An' }));
    fireEvent.click(await screen.findByTestId('computer-device-revoke-confirm'));
    await waitFor(() => expect(api.calls.filter((call) => call.method === 'DELETE' && call.url.endsWith(DEVICE_ID)))
      .toHaveLength(1));
  });
});

describe('ComputerDeviceChip', () => {
  it('stays hidden without a connected computer', async () => {
    const api = stubFetch((url) => (url.includes('/computer/devices') ? jsonResponse({ items: [] }) : undefined));
    const { container } = render(<ComputerDeviceChip conversationId="conv-1" devUser={MANAGER} />);
    await waitFor(() => expect(api.callsTo('/computer/devices')).toHaveLength(1));
    expect(container).toBeEmptyDOMElement();
    expect(api.callsTo('/conversations/conv-1/device')).toHaveLength(0);
  });

  it('switches the conversation from the cloud computer to your computer', async () => {
    const api = stubFetch((url, init) => {
      if (url.endsWith('/computer/conversations/conv-1/device')) {
        const chosen = init?.method === 'PUT';
        return jsonResponse({ device: chosen ? device() : null, devices: [device()] });
      }
      if (url.includes('/computer/devices')) return jsonResponse({ items: [device()] });
      return undefined;
    });
    render(<ComputerDeviceChip conversationId="conv-1" devUser={MANAGER} />);
    const chip = await screen.findByTestId('computer-device-chip');
    expect(chip).toHaveTextContent('Máy cloud');
    fireEvent.click(chip);
    const menu = screen.getByRole('menu', { name: 'Máy tính cho hội thoại này' });
    expect(within(menu).getByRole('menuitemradio', { name: /Máy tính cloud/ })).toHaveAttribute('aria-checked', 'true');
    fireEvent.click(within(menu).getByRole('menuitemradio', { name: /Laptop của An/ }));
    await waitFor(() => expect(screen.getByTestId('computer-device-chip')).toHaveTextContent('Laptop của An'));
    const put = api.calls.find((call) => call.method === 'PUT');
    expect(put?.body).toEqual({ device_id: DEVICE_ID });
  });
});

describe('ComputerDeviceChip before the conversation exists', () => {
  it('keeps the choice for the new conversation (applied before its first message)', async () => {
    setDraftDevice(MANAGER, null);
    const api = stubFetch((url) => (url.includes('/computer/devices') ? jsonResponse({ items: [device()] }) : undefined));
    render(<ComputerDeviceChip conversationId={null} devUser={MANAGER} />);
    fireEvent.click(await screen.findByTestId('computer-device-chip'));
    fireEvent.click(screen.getByRole('menuitemradio', { name: /Laptop của An/ }));
    await waitFor(() => expect(screen.getByTestId('computer-device-chip')).toHaveTextContent('Laptop của An'));
    expect(draftDevice(MANAGER)).toBe(DEVICE_ID);
    expect(api.calls.filter((call) => call.method === 'PUT')).toHaveLength(0);
    setDraftDevice(MANAGER, null);
  });
});

describe('ApprovalPanel step on your computer', () => {
  const step: ComputerStepView = {
    kind: 'action', action_id: `ca_${'c'.repeat(32)}`, session_id: `cs_${'a'.repeat(32)}`, tool: 'browser',
    member: 'navigate', url: 'about:blank', title: '', domain: 'shop.example', origin: 'https://shop.example',
    target_name: '', highlight: null, reason: 'device_site', reason_detail: '', handoff_kind: null,
    description: 'mở trang shop.example', viewport: [1280, 800], device_id: DEVICE_ID,
  };
  const view = {
    proposal_id: 'run-9:step', revision: 1, version: 1, run_id: 'run-9', status: 'pending', approver_ref: MANAGER,
    action: 'step.approval', recipient_ref: MANAGER, candidates: [], content_digest: 'digest',
    expires_at: new Date(Date.now() + 3_600_000).toISOString(), source_refs: [], effect_ref: null, kind: 'step',
    step: { description: step.description, reason: 'x', origin: 'approval_rule', agent_ref: 'sample-orchestrator',
      action: null, corpus_refs: [], computer: step },
    canonical_payload: { title: 'Máy tính', summary: step.description },
  } as ApprovalView;

  it('names the computer and always allows the site on it before approving', async () => {
    const api = stubFetch((url) => {
      if (url.endsWith(`/approvals/${encodeURIComponent(view.proposal_id)}`)) return jsonResponse(view);
      if (url.includes('/screenshot')) return new Response('jpeg', { headers: { 'content-type': 'image/jpeg' } });
      if (url.endsWith(`/devices/${DEVICE_ID}/sites`)) {
        return jsonResponse({ site: 'shop.example', items: [{ site: 'shop.example', created_at: NOW }] });
      }
      if (url.includes('/computer/devices')) return jsonResponse({ items: [device()] });
      if (url.includes('/decisions')) {
        return jsonResponse({ decision_id: 'd1', proposal_id: view.proposal_id, proposal_revision: 1, choice: 'approve',
          processing_status: 'accepted' }, 202);
      }
      return undefined;
    });
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:shot'), revokeObjectURL: vi.fn() }));
    render(<WithDirectory><ApprovalPanel proposalId={view.proposal_id} devUser={MANAGER} onClose={vi.fn()} /></WithDirectory>);
    expect(await screen.findByTestId('computer-step-reason')).toHaveTextContent('chưa mở site này trên máy tính của bạn');
    // Tên máy tới sau thẻ (danh sách máy tải riêng): chờ tên, không chỉ chờ ô.
    await waitFor(() => expect(screen.getByTestId('computer-step-device')).toHaveTextContent('Laptop của An'));
    // Phiên vừa mở chưa có trang: không hiện dòng "Trang about:blank" và ảnh trắng, chỉ site sắp mở.
    expect(screen.queryByText('about:blank')).toBeNull();
    expect(api.callsTo('/screenshot')).toHaveLength(0);
    const always = screen.getByTestId('computer-step-always-allow');
    expect(always.closest('label')).toHaveTextContent('Luôn cho phép shop.example trên Laptop của An');
    fireEvent.click(always);
    fireEvent.click(screen.getByLabelText(/Cho phép/, { selector: 'input[value="approve"]' }));
    fireEvent.click(screen.getByRole('button', { name: 'Cho phép bước này' }));
    await waitFor(() => expect(api.callsTo('/decisions')).toHaveLength(1));
    const order = api.calls.map((call) => call.url).filter((url) => url.endsWith('/sites') || url.includes('/decisions'));
    expect(order[0]).toContain(`/devices/${DEVICE_ID}/sites`);
    expect(api.callsTo(`/devices/${DEVICE_ID}/sites`)[0].body).toEqual({ site: 'shop.example' });
  });
});
