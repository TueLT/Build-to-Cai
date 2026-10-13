import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { LoadingRegion, SkeletonTable } from './Loading';

describe('LoadingRegion (trạng thái đang tải dùng chung)', () => {
  it('chưa biết bố cục: vùng aria-busy và dòng chữ role="status" kèm nhãn, không vòng xoay', () => {
    const { container } = render(<LoadingRegion loading label="Đang tải việc…"><p>Nội dung</p></LoadingRegion>);
    expect(container.firstChild).toHaveAttribute('aria-busy', 'true');
    expect(screen.getByRole('status')).toHaveTextContent('Đang tải việc…');
    expect(container.querySelector('.working-dot, .animate-spin')).toBeNull();
    expect(screen.queryByText('Nội dung')).toBeNull();
  });

  it('biết bố cục: hiện skeleton thay dòng chữ, vẫn có nhãn cho trình đọc màn hình', () => {
    const { container } = render(
      <LoadingRegion loading label="Đang tải thành viên…" skeleton={<SkeletonTable columns={3} rows={2} />}>
        <p>Nội dung</p>
      </LoadingRegion>,
    );
    expect(container.firstChild).toHaveAttribute('aria-busy', 'true');
    expect(screen.queryByRole('status')).toBeNull();
    expect(screen.getByText('Đang tải thành viên…')).toHaveClass('sr-only');
    expect(container.querySelectorAll('.skeleton')).toHaveLength(3 + 3 * 2);
  });

  it('tải xong: bỏ aria-busy, chỉ báo được thay bằng nội dung thật', () => {
    const { container } = render(<LoadingRegion loading={false} label="Đang tải…"><p>Nội dung</p></LoadingRegion>);
    expect(container.firstChild).not.toHaveAttribute('aria-busy');
    expect(screen.queryByRole('status')).toBeNull();
    expect(container.querySelector('.skeleton')).toBeNull();
    expect(screen.getByText('Nội dung')).toBeInTheDocument();
  });
});
