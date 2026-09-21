import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { RoutinePanel } from './RoutinePanel';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

const routine = { routine_id: 'routine-1', agent_id: 'agent-headline', creator_ref: 'user-van-hanh', task_content: 'Fixture headline', schedule: '09:00', timezone: 'Asia/Ho_Chi_Minh', enabled: false, version: 3, conversation_id: 'conv-routine' };

describe('Routine thật', () => {
  it('chạy thủ công routine tắt lịch, mở đúng conversation và chỉ gửi một mutation', async () => {
    const open = vi.fn();
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/trigger')) return jsonResponse({ routine_id: 'routine-1', trigger_id: 'trig', conversation_id: 'conv-routine' }, 202);
      if (url.endsWith('/routines') && (!init?.method || init.method === 'GET')) return jsonResponse({ items: [routine] });
    });
    render(<RoutinePanel devUser="user-van-hanh" onOpenConversation={open} />);
    const trigger = await screen.findByRole('button', { name: 'Chạy ngay routine Fixture headline' });
    fireEvent.click(trigger); fireEvent.click(trigger);
    await waitFor(() => expect(open).toHaveBeenCalledWith('conv-routine'));
    expect(stub.callsTo('/trigger')).toHaveLength(1);
    expect(stub.callsTo('/trigger')[0].headers['X-Dev-User']).toBe('user-van-hanh');
    expect(stub.callsTo('/trigger')[0].headers['Idempotency-Key']).toBeTruthy();
  });

  it('sửa đủ cấu hình với expected_version; giữ form và báo lỗi conflict', async () => {
    const stub = stubFetch((url, init) => {
      if (init?.method === 'PATCH') return errorResponse(409, 'conflict', 'Version cũ');
      if (url.endsWith('/routines')) return jsonResponse({ items: [routine] });
    });
    render(<RoutinePanel devUser="user-van-hanh" onOpenConversation={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Sửa routine Fixture headline' }));
    fireEvent.change(screen.getByLabelText('Giờ chạy hằng ngày'), { target: { value: '10:30' } });
    fireEvent.click(screen.getByLabelText('Bật lịch tự động'));
    fireEvent.click(screen.getByRole('button', { name: 'Lưu routine' }));
    await screen.findByRole('alert');
    expect(stub.calls.find(call => call.method === 'PATCH')?.body).toEqual({ agent_id: 'agent-headline', task_content: 'Fixture headline', schedule: '10:30', timezone: 'Asia/Ho_Chi_Minh', enabled: true, expected_version: 3 });
    expect(screen.getByLabelText('Giờ chạy hằng ngày')).toHaveValue('10:30');
  });

  it('tạo routine không lấy actor từ UI; quyền bị từ chối không hiển thị danh sách giả', async () => {
    let denied = false;
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/routines') && init?.method === 'POST') { denied = true; return jsonResponse(routine, 201); }
      if (url.endsWith('/routines')) return denied ? errorResponse(403, 'denied', 'Đã thu hồi quyền') : jsonResponse({ items: [] });
    });
    render(<RoutinePanel devUser="user-van-hanh" onOpenConversation={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tạo routine' }));
    fireEvent.change(screen.getByLabelText('Nội dung công việc'), { target: { value: 'Theo dõi fixture' } });
    fireEvent.change(screen.getByLabelText('Giờ chạy hằng ngày'), { target: { value: '09:00' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu routine' }));
    await screen.findByRole('alert');
    expect(stub.calls.find(call => call.method === 'POST')?.body).toEqual({ agent_id: 'agent-headline', task_content: 'Theo dõi fixture', schedule: '09:00', timezone: 'Asia/Ho_Chi_Minh', enabled: false });
    expect(screen.queryByText('Fixture headline')).not.toBeInTheDocument();
  });
});
