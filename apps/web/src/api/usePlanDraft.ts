/**
 * Kế hoạch đang soạn của một run gốc (Spec 062 §3): tên các bước từ frame tạm `plan.drafting`. Chỉ để hiện "Đang lập kế
 * hoạch…" và các bước hiện dần; null = không có bản nháp (chưa gọi `propose_plan`, mất kết nối, hoặc đã có kế hoạch
 * thật — người gọi bỏ bản nháp khi run có kế hoạch).
 */
import { useEffect, useState } from 'react';
import { useStreamUpdates } from './useWorkspaceStream';

export function usePlanDraft(runId: string | null | undefined): string[] | null {
  const { subscribePlanDrafting } = useStreamUpdates();
  const [steps, setSteps] = useState<string[] | null>(null);
  useEffect(() => {
    setSteps(null);
    if (!runId) return;
    return subscribePlanDrafting((event) => {
      if (event.kind === 'reset') setSteps(null);
      else if (event.frame.run_id === runId) setSteps(event.frame.steps);
    });
  }, [runId, subscribePlanDrafting]);
  return steps;
}
