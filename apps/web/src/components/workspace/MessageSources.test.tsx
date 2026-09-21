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

describe('Evidence fixture', () => {
  const fixture = { ...source, source_id: 'fixture-metrics', locator: 'fixture://fixture-metrics' };
  it('đọc bảng bằng source ID/hash và identity, không request locator', async () => {
    const stub = stubFetch(() => jsonResponse({ source_ref: fixture, kind: 'metrics', title: 'Bảng fixture', body: 'Nguồn kiểm thử', rows: [{ row_id: 'row-1', value: 42 }], passage_locator: null }));
    render(<MessageSources sources={[fixture]} devUser="user-hr" />);
    fireEvent.click(screen.getByRole('button', { name: 'Xem nguồn: fixture-metrics' }));
    await screen.findByRole('table');
    expect(screen.getByText('row-1')).toBeInTheDocument();
    expect(screen.getByText('42')).toBeInTheDocument();
    expect(stub.calls[0].url).toBe('/api/v1/sources/fixture-metrics?expected_hash=hash-1');
    expect(stub.calls[0].headers['X-Dev-User']).toBe('user-hr');
  });
  it('hiện passage KB đúng phiên bản', async () => {
    stubFetch(() => jsonResponse({ source_ref: fixture, kind: 'knowledge', title: 'KB fixture', body: 'Đoạn trích fixture', rows: [], passage_locator: 'Mục 1' }));
    render(<MessageSources sources={[fixture]} devUser="user-hr" />);
    fireEvent.click(screen.getByRole('button', { name: 'Xem nguồn: fixture-metrics' }));
    await screen.findByText('Đoạn trích fixture');
    expect(screen.getByText('Vị trí: Mục 1')).toBeInTheDocument();
  });
  it('không hiện body nếu phiên bản response không khớp citation', async () => {
    stubFetch(() => jsonResponse({ source_ref: { ...fixture, source_version: 'v2' }, kind: 'knowledge', title: 'Wrong', body: 'Không được hiện', rows: [], passage_locator: null }));
    render(<MessageSources sources={[fixture]} devUser="user-hr" />);
    fireEvent.click(screen.getByRole('button', { name: 'Xem nguồn: fixture-metrics' }));
    await screen.findByRole('alert');
    expect(screen.queryByText('Không được hiện')).not.toBeInTheDocument();
  });
});
