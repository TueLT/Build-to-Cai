import { useStreamUpdates } from '../../api/useWorkspaceStream';
import { useApiResource } from '../../api/useApiResource';
import { ApiError, getTaskDetail } from '../../api/client';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { MessageSources } from './MessageSources';
import { TASK_STATUS_LABEL } from './apiLabels';
import { useRefDisplay } from './identityDisplay';

/**
 * Nội dung bàn giao đã duyệt của một task, đọc từ GET /tasks/{task_id}/detail: title,
 * summary, observations/hypotheses/limitations và bằng chứng nguồn. BE thẩm định lại
 * membership + task.read + source.read cho TỪNG lần đọc; thiếu một quyền là deny toàn bộ
 * detail kể cả title/summary, nên các trạng thái 403/409 được xử lý riêng ở đây.
 */
export function TaskEvidenceSection({ taskId, devUser }: { taskId: string; devUser: string }) {
  const stream = useStreamUpdates();
  const refDisplay = useRefDisplay();
  const detail = useApiResource(signal => getTaskDetail(taskId, { devUser, signal }), [taskId, devUser, stream.revision], undefined, `task-detail:${devUser}:${taskId}`);
  const data = detail.loading || detail.error ? null : detail.data;
  const payload = data?.canonical_payload;

  if (detail.loading) return <ApiLoading label="Đang kiểm tra quyền và đọc nội dung…" />;
  if (detail.error) return <TaskEvidenceError error={detail.error} onRetry={detail.reload} />;
  if (!data) return null;

  return <div className="space-y-4 text-sm break-words">
    <h3 className="font-semibold">{payload?.title ?? data.task.objective}</h3>
    <p className="text-xs text-[var(--muted-foreground)]">{TASK_STATUS_LABEL[data.task.status]} · Người nhận: {refDisplay(data.task.assignee_ref).label}</p>
    {payload && <>
      <p className="text-xs text-[var(--muted-foreground)]">Nội dung bàn giao đã duyệt · revision {data.proposal_revision}</p>
      <p className="whitespace-pre-wrap">{payload.summary}</p>
      {!!payload.observations?.length && <section className="space-y-2"><h4 className="font-medium">Quan sát</h4>{payload.observations.map((item, i) => <div key={i}><p>{item.statement}</p><p className="text-xs text-[var(--muted-foreground)]">{item.source_refs.join(' · ')}{item.metric_id ? ` · ${item.metric_id}` : ''}{item.formula_ref ? ` · ${item.formula_ref}` : ''}</p></div>)}</section>}
      {!!payload.hypotheses?.length && <section className="space-y-2"><h4 className="font-medium">Giả thuyết cần xác minh</h4>{payload.hypotheses.map((item, i) => <div key={i}><p>{item.statement}</p><p className="text-xs">Cơ sở: {item.basis}</p><p className="text-xs">Cần xác minh: {item.needs_verification}</p><p className="text-xs text-[var(--muted-foreground)]">{item.source_refs?.join(' · ')}</p></div>)}</section>}
      {!!payload.limitations?.length && <section><h4 className="font-medium">Giới hạn</h4><ul className="list-disc pl-4">{payload.limitations.map((item, i) => <li key={i}>{item}</li>)}</ul></section>}
      {payload.requested_followup && <section><h4 className="font-medium">Việc cần làm tiếp</h4><p className="whitespace-pre-wrap">{payload.requested_followup}</p></section>}
    </>}
    {!!data.source_refs.length && <section className="space-y-2 border-t border-[var(--border)] pt-3"><h4 className="font-medium">Bằng chứng đã sử dụng</h4><MessageSources sources={data.source_refs} devUser={devUser} collapsed={false} /></section>}
    <button type="button" className="btn ghost text-xs" onClick={detail.reload}>Tải lại nội dung</button>
  </div>;
}

function TaskEvidenceError({ error, onRetry }: { error: ApiError; onRetry: () => void }) {
  // 409: task không gắn với handoff effect đã duyệt (vd task điều tra) — trạng thái bình thường.
  if (error.status === 409) {
    return <p className="text-xs text-[var(--muted-foreground)] italic">Task không có nội dung bàn giao đã duyệt.</p>;
  }
  // 403: thiếu task.read/source.read hiện hành — deny toàn bộ detail, không hiển thị gì thêm.
  if (error.status === 403) {
    return <p className="text-xs text-[var(--muted-foreground)] italic">Bạn không có quyền đọc nội dung bàn giao của task này.</p>;
  }
  return <ApiErrorBanner error={error} onRetry={onRetry} />;
}
