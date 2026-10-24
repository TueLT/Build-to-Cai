import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  asApiError, getArtifactData, refreshArtifact, type ApiError, type ArtifactDataError, type ArtifactDataView,
} from '../../../api/client';
import type { CardData } from './HtmlCard';
import { clockTime, zonedParts } from '../../../lib/locale';

/**
 * Số liệu làm mới được của thẻ trên workspace (Spec 068 §7). Thẻ có nguồn (`refreshable`) lấy snapshot của người xem
 * (`GET /me/artifacts/{ref}/data`: số của lần làm mới gần nhất, hoặc số đầu ở header artifact) và làm mới bằng nút
 * (`POST …/refresh`: platform gọi lại tool theo quyền của người xem, không gọi model). Thẻ Template có nguồn mà người xem chưa
 * có snapshot (`data: null`) tự làm mới **một lần** khi thẻ hiện. 429 `refresh_too_soon` khoá nút tới hết `retry_after`.
 *
 * `card` là đối tượng ổn định cho tới lần có số mới: `HtmlCard` nhận số mới bằng `cai-card:data`, không dựng lại khung.
 */

export interface DataCard {
  ref: string;
  /** Đổi khi thẻ dựng lại (version / sha256 mới): snapshot cũ bỏ, đọc lại. */
  revision: string;
  /** Thẻ Template: tự làm mới một lần nếu chưa có snapshot. */
  auto: boolean;
}

export interface ArtifactDataState {
  /** Số liệu đưa vào thẻ; null = chưa có (hoặc đang đọc). */
  card: CardData | null;
  /** Mốc ISO của số liệu; null khi chưa có số. */
  asOf: string | null;
  /** Lỗi từng nguồn của lần làm mới gần nhất. */
  errors: ArtifactDataError[];
  refreshing: boolean;
  /** Nút bị khoá do bấm dồn (429) tới `lockedUntil` (ms epoch); null = không khoá. */
  lockedUntil: number | null;
}

interface Entry extends ArtifactDataState {
  revision: string;
}

/** Số liệu server trả → đối tượng đưa vào thẻ (rỗng = chưa có số). */
export function toCardData(view: ArtifactDataView): CardData | null {
  const values = view.data;
  if (!values || Object.keys(values).length === 0) return null;
  return { values, dataAsOf: view.data_as_of ?? null, errors: view.errors ?? [] };
}

/** Câu "Số liệu lúc HH:MM ngày DD/MM" theo múi giờ hiển thị (Spec 140 §8c); mốc không đọc được → null. */
export function dataStamp(asOf: string | null): { time: string; date: string } | null {
  if (!asOf) return null;
  const moment = new Date(asOf);
  if (Number.isNaN(moment.getTime())) return null;
  const pad = (value: number) => String(value).padStart(2, '0');
  const { day, month } = zonedParts(moment);
  return { time: clockTime(moment), date: `${pad(day)}/${pad(month)}` };
}

const EMPTY: ArtifactDataState = { card: null, asOf: null, errors: [], refreshing: false, lockedUntil: null };

export function useArtifactData(devUser: string, cards: DataCard[], onError?: (error: ApiError) => void) {
  const [entries, setEntries] = useState<Record<string, Entry>>({});
  /** Thẻ đã tự làm mới trong phiên này (theo người + ref + revision): không lặp lại khi thẻ hiện lại. */
  const autoTried = useRef(new Set<string>());
  const requested = useRef(new Set<string>());
  const errorRef = useRef(onError);
  errorRef.current = onError;

  useEffect(() => {
    setEntries({});
    autoTried.current.clear();
    requested.current.clear();
  }, [devUser]);

  const patch = useCallback((ref: string, revision: string, change: Partial<Entry>) => {
    setEntries((current) => {
      const previous = current[ref]?.revision === revision ? current[ref] : { ...EMPTY, revision };
      return { ...current, [ref]: { ...previous, ...change, revision } };
    });
  }, []);

  const apply = useCallback((ref: string, revision: string, view: ArtifactDataView) => {
    patch(ref, revision, { card: toCardData(view), asOf: view.data ? view.data_as_of ?? null : null, errors: view.errors ?? [],
      refreshing: false });
  }, [patch]);

  const refreshCard = useCallback(async (ref: string, revision: string, silent = false) => {
    patch(ref, revision, { refreshing: true });
    try {
      apply(ref, revision, await refreshArtifact(ref, { devUser }));
    } catch (cause) {
      const error = asApiError(cause);
      if (error.status === 429) {
        const seconds = Number(error.details.retry_after) || 5;
        patch(ref, revision, { refreshing: false, lockedUntil: Date.now() + seconds * 1000 });
        window.setTimeout(() => patch(ref, revision, { lockedUntil: null }), seconds * 1000);
      } else {
        patch(ref, revision, { refreshing: false });
        if (!silent) errorRef.current?.(error);
      }
    }
  }, [devUser, patch, apply]);

  // Đọc snapshot của từng thẻ có nguồn khi thẻ hiện (một lần mỗi revision); thẻ Template chưa có snapshot → làm mới một lần.
  const key = cards.map((card) => `${card.ref}|${card.revision}|${card.auto ? 1 : 0}`).join(',');
  useEffect(() => {
    const controllers: AbortController[] = [];
    for (const card of cards) {
      const id = `${devUser}|${card.ref}|${card.revision}`;
      if (requested.current.has(id)) continue;
      requested.current.add(id);
      const controller = new AbortController();
      controllers.push(controller);
      getArtifactData(card.ref, { devUser, signal: controller.signal })
        .then((view) => {
          apply(card.ref, card.revision, view);
          if (card.auto && view.data === null && !autoTried.current.has(id)) {
            autoTried.current.add(id);
            void refreshCard(card.ref, card.revision, true);
          }
        })
        .catch((cause) => {
          requested.current.delete(id);
          if (controller.signal.aborted || cause instanceof DOMException) return;
          errorRef.current?.(asApiError(cause));
        });
    }
    return () => controllers.forEach((controller) => controller.abort());
    // `key` đủ đại diện cho `cards`: effect chạy lại khi tập thẻ có nguồn hoặc revision đổi.
  }, [key, devUser, apply, refreshCard]);

  const revisions = useMemo(() => new Map(cards.map((card) => [card.ref, card.revision])), [cards]);
  const refresh = useCallback((ref: string) => {
    const revision = revisions.get(ref);
    const entry = entries[ref];
    if (revision === undefined || entry?.refreshing || (entry?.lockedUntil ?? 0) > Date.now()) return;
    void refreshCard(ref, revision);
  }, [revisions, entries, refreshCard]);

  const stateOf = useCallback((ref: string): ArtifactDataState => {
    const entry = entries[ref];
    return entry && entry.revision === revisions.get(ref) ? entry : EMPTY;
  }, [entries, revisions]);
  return { stateOf, refresh };
}
