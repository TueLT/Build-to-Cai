import { useState } from 'react';
import { useStreamUpdates } from '../../api/useWorkspaceStream';
import { useApiResource } from '../../api/useApiResource';
import { ApiError, getTaskDetail } from '../../api/client';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { Disclosure } from '../common/Disclosure';
import { Markdown } from '../common/Markdown';
import { MessageSources } from './MessageSources';

/** Nội dung dài hơn ngưỡng này thì thu gọn còn 6 dòng, có nút "Xem đầy đủ". */
const SUMMARY_CLAMP_CHARS = 320;
const SUMMARY_CLAMP_LINES = 6;

/**
 * Nội dung bàn giao đã duyệt của một task, đọc từ GET /tasks/{task_id}/detail: title,
 * summary, observations/hypotheses/limitations và bằng chứng nguồn. BE thẩm định lại
 * membership + task.read + source.read cho TỪNG lần đọc; thiếu một quyền là deny toàn bộ
 * detail kể cả title/summary, nên các trạng thái 403/409 được xử lý riêng ở đây.
 */
export function TaskEvidenceSection({ taskId, devUser }: { taskId: string; devUser: string }) {
  const stream = useStreamUpdates();
  const [expanded, setExpanded] = useState(false);
  const detail = useApiResource(signal => getTaskDetail(taskId, { devUser, signal }), [taskId, devUser, stream.revision], undefined, `task-detail:${devUser}:${taskId}`);
  const data = detail.loading || detail.error ? null : detail.data;
  const payload = data?.canonical_payload;

  if (detail.loading) return <ApiLoading label="Đang kiểm tra quyền và đọc nội dung…" />;
  if (detail.error) return <TaskEvidenceError error={detail.error} onRetry={detail.reload} />;
  if (!data) return null;

  // Tiêu đề, trạng thái, người nhận đã có ở đầu Inspector: ở đây chỉ còn nội dung bàn giao.
  const summary = payload?.summary ?? '';
  const long = summary.length > SUMMARY_CLAMP_CHARS || summary.split('\n').length > SUMMARY_CLAMP_LINES;
  const hasAnalysis = Boolean(payload?.observations?.length || payload?.hypotheses?.length || payload?.limitations?.length);
  return <section aria-label="Nội dung bàn giao" className="space-y-3 text-xs break-words">
    <div className="flex items-center justify-between gap-2">
      <h3 className="text-[11px] font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
        Nội dung bàn giao{payload ? ` · revision ${data.proposal_revision}` : ''}
      </h3>
      <button type="button" className="text-[11px] text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:underline" onClick={detail.reload}>
        Tải lại
      </button>
    </div>
    {payload && <>
      {payload.title && payload.title !== data.task.objective && <p className="font-semibold">{payload.title}</p>}
      <div className="space-y-1">
        {/* Thu gọn bằng chiều cao (~6 dòng) + mờ dần: line-clamp không cắt đúng khi markdown có nhiều khối (tiêu đề, danh sách). */}
        <Markdown className={`text-sm leading-6 ${long && !expanded
          ? 'max-h-36 overflow-hidden [mask-image:linear-gradient(to_bottom,black_65%,transparent)]' : ''}`}>
          {summary}
        </Markdown>
        {long && (
          <button type="button" aria-expanded={expanded} className="text-[11px] font-medium text-[var(--blue)] hover:underline"
            onClick={() => setExpanded(value => !value)}>
            {expanded ? 'Thu gọn' : 'Xem đầy đủ'}
          </button>
        )}
      </div>
      {payload.requested_followup && (
        <div className="rounded-lg border border-[var(--amber)]/30 bg-[var(--amber-soft)] p-3">
          <p className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-[var(--amber)]">Việc cần làm tiếp</p>
          <Markdown>{payload.requested_followup}</Markdown>
        </div>
      )}
      {hasAnalysis && (
        <Disclosure label="Phân tích chi tiết">
          <div className="space-y-3">
            {!!payload.observations?.length && <section className="space-y-2"><h4 className="font-medium">Quan sát</h4>{payload.observations.map((item, i) => <div key={i}><p>{item.statement}</p><p className="text-[var(--muted-foreground)]">{item.source_refs.join(' · ')}{item.metric_id ? ` · ${item.metric_id}` : ''}{item.formula_ref ? ` · ${item.formula_ref}` : ''}</p></div>)}</section>}
            {!!payload.hypotheses?.length && <section className="space-y-2"><h4 className="font-medium">Giả thuyết cần xác minh</h4>{payload.hypotheses.map((item, i) => <div key={i}><p>{item.statement}</p><p>Cơ sở: {item.basis}</p><p>Cần xác minh: {item.needs_verification}</p><p className="text-[var(--muted-foreground)]">{item.source_refs?.join(' · ')}</p></div>)}</section>}
            {!!payload.limitations?.length && <section><h4 className="font-medium">Giới hạn</h4><ul className="list-disc pl-4">{payload.limitations.map((item, i) => <li key={i}>{item}</li>)}</ul></section>}
          </div>
        </Disclosure>
      )}
    </>}
    {!!data.source_refs.length && (
      <Disclosure label={`Bằng chứng đã sử dụng (${data.source_refs.length})`}>
        <MessageSources sources={data.source_refs} devUser={devUser} collapsed={false} />
      </Disclosure>
    )}
  </section>;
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
