import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { MessageSources } from './MessageSources';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
const source = { source_id: 'source-headline', provider: 'fixture' as const, locator: '/api/v1/demo/headline', content_hash: 'hash-1', source_version: 'v1', synthetic: true, access_ref: 'access', citation_ref: 'citation', connection_ref: 'fixture' };

describe('Citation headline', () => {
  it('đọc endpoint cố định với identity và đúng hash, ghi rõ mô phỏng', async () => {
    const stub = stubFetch(() => jsonResponse({ source_id: source.source_id, content_hash: 'hash-1', title: 'Fixture title', body: 'Fixture body', synthetic: true, version: 'v1' }));
    render(<MessageSources sources={[source]} devUser="user-van-hanh" />);
    fireEvent.click(screen.getByRole('button', { name: 'Xem nguồn headline mô phỏng' }));
    await screen.findByText('Fixture body');
    expect(screen.getByText('Dữ liệu mô phỏng — không phải tin tức thật')).toBeInTheDocument();
    expect(stub.calls[0].url).toBe('/api/v1/demo/headline?expected_hash=hash-1');
    expect(stub.calls[0].headers['X-Dev-User']).toBe('user-van-hanh');
  });
  it('hash cũ hoặc quyền bị thu hồi không hiện nội dung nguồn', async () => {
    stubFetch(() => errorResponse(409, 'source_changed', 'Nguồn đã đổi'));
    render(<MessageSources sources={[source]} devUser="user-van-hanh" />);
    fireEvent.click(screen.getByRole('button', { name: 'Xem nguồn headline mô phỏng' }));
    await screen.findByRole('alert');
    expect(screen.queryByText('Dữ liệu mô phỏng — không phải tin tức thật')).not.toBeInTheDocument();
  });
  it('không biến locator tùy ý thành link hoặc request', async () => {
    const stub = stubFetch(() => jsonResponse({}));
    render(<MessageSources sources={[{ ...source, locator: 'https://untrusted.example' }]} devUser="user-van-hanh" />);
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    await waitFor(() => expect(stub.calls).toHaveLength(0));
  });
});
