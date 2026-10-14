import React from 'react';
import { ArrowUpRight } from 'lucide';
import { MorphIcon } from '../../common/MorphIcon';
import type { Tone, WidgetBlock } from './widgetSpec';

/** Thư viện khối của widget: mọi widget (platform hay người dùng tạo) đều vẽ bằng các khối này. */

const TONE_TEXT: Record<Tone, string> = {
  default: 'text-[var(--foreground)]',
  good: 'text-[var(--green)]',
  warn: 'text-[var(--amber)]',
  bad: 'text-[var(--red)]',
  info: 'text-[var(--info)]',
};

const TONE_FILL: Record<Tone, string> = {
  default: 'bg-[var(--foreground)]/70',
  good: 'bg-[var(--green)]',
  warn: 'bg-[var(--amber)]',
  bad: 'bg-[var(--red)]',
  info: 'bg-[var(--info)]',
};

const TONE_SOFT: Record<Tone, string> = {
  default: 'bg-[var(--secondary)]',
  good: 'bg-[var(--green-soft)]',
  warn: 'bg-[var(--amber-soft)]',
  bad: 'bg-[var(--red-soft)]',
  info: 'bg-[var(--info-soft)]',
};

function Stats({ block }: { block: Extract<WidgetBlock, { type: 'stats' }> }) {
  // 4 thẻ: lưới 2×2 (lưới 3 cột để lại một thẻ lẻ ở hàng dưới).
  const columns = block.items.length === 4 ? 'sm:grid-cols-2' : 'sm:grid-cols-3';
  return (
    <div className={`grid grid-cols-2 gap-2 ${columns}`}>
      {block.items.map((item) => (
        <div key={item.label} className="min-w-0 rounded-lg bg-[var(--secondary)] px-3 py-2.5">
          <div className="truncate text-xs text-[var(--muted-foreground)]">{item.label}</div>
          <div className={`text-xl font-semibold tabular-nums tracking-tight ${TONE_TEXT[item.tone ?? 'default']}`}>{item.value}</div>
          {item.hint && <div className="truncate text-xs text-[var(--muted-foreground)]">{item.hint}</div>}
        </div>
      ))}
    </div>
  );
}

function Bars({ block }: { block: Extract<WidgetBlock, { type: 'bars' }> }) {
  const max = Math.max(1, ...block.items.map((item) => item.value));
  return (
    <div className="space-y-1.5">
      {block.title && <div className="text-xs font-medium text-[var(--muted-foreground)]">{block.title}</div>}
      {block.items.map((item) => (
        <div key={item.label} className="grid grid-cols-[6.5rem_minmax(0,1fr)_3rem] items-center gap-2 text-xs">
          <span className="truncate text-[var(--foreground)]">{item.label}</span>
          <span className="h-2 overflow-hidden rounded-full bg-[var(--secondary)]">
            <span
              className={`block h-full rounded-full ${TONE_FILL[item.tone ?? 'default']} iw-grow`}
              style={{ width: `${(item.value / max) * 100}%` }}
            />
          </span>
          <span className="text-right tabular-nums text-[var(--muted-foreground)]">
            {item.value}{block.unit ? ` ${block.unit}` : ''}
          </span>
        </div>
      ))}
    </div>
  );
}

function Progress({ block }: { block: Extract<WidgetBlock, { type: 'progress' }> }) {
  const pct = Math.round((block.value / Math.max(1, block.max)) * 100);
  return (
    <div className="space-y-1.5">
      <div className="flex items-baseline justify-between gap-2 text-xs">
        <span className="font-medium text-[var(--foreground)]">{block.label}</span>
        <span className="tabular-nums text-[var(--muted-foreground)]">{block.value}/{block.max} · {pct}%</span>
      </div>
      <div className="h-2.5 overflow-hidden rounded-full bg-[var(--secondary)]">
        <div className={`h-full rounded-full ${TONE_FILL[block.tone ?? 'info']} iw-grow`} style={{ width: `${pct}%` }} />
      </div>
      {block.hint && <div className="text-xs text-[var(--muted-foreground)]">{block.hint}</div>}
    </div>
  );
}

function List({ block }: { block: Extract<WidgetBlock, { type: 'list' }> }) {
  return (
    <ul className="divide-y divide-[var(--border)]">
      {block.items.map((item) => (
        <li key={item.title} className="flex items-start gap-2.5 py-2">
          <span className={`mt-1.5 h-1.5 w-1.5 flex-none rounded-full ${TONE_FILL[item.tone ?? 'default']}`} />
          <div className="min-w-0">
            <div className="text-[13px] text-[var(--foreground)]">{item.title}</div>
            {item.meta && <div className="text-xs text-[var(--muted-foreground)]">{item.meta}</div>}
          </div>
        </li>
      ))}
    </ul>
  );
}

function Note({ block }: { block: Extract<WidgetBlock, { type: 'note' }> }) {
  return (
    <p className={`rounded-lg px-3 py-2 text-xs leading-relaxed ${TONE_SOFT[block.tone ?? 'default']} ${TONE_TEXT[block.tone ?? 'default']}`}>
      {block.text}
    </p>
  );
}

function Actions({ block, onAction }: { block: Extract<WidgetBlock, { type: 'actions' }>; onAction?: (prompt: string) => void }) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {block.items.map((item) => (
        <button
          key={item.label}
          type="button"
          title={item.prompt}
          disabled={!onAction}
          onClick={() => onAction?.(item.prompt)}
          className="inline-flex items-center gap-1 rounded-full border border-[var(--border)] px-2.5 py-1 text-xs font-medium text-[var(--foreground)] transition hover:border-[var(--foreground)]/30 hover:bg-[var(--secondary)]"
        >
          {item.label}
          <MorphIcon icon={ArrowUpRight} size={12} className="text-[var(--muted-foreground)]" />
        </button>
      ))}
    </div>
  );
}

export function WidgetBlockView({ block, onAction }: { block: WidgetBlock; onAction?: (prompt: string) => void }) {
  switch (block.type) {
    case 'stats': return <Stats block={block} />;
    case 'bars': return <Bars block={block} />;
    case 'progress': return <Progress block={block} />;
    case 'list': return <List block={block} />;
    case 'note': return <Note block={block} />;
    case 'actions': return <Actions block={block} onAction={onAction} />;
  }
}

/** Các khối xếp dọc; khối mới thêm (đang stream) hiện dần. */
export function WidgetBody({ blocks, onAction }: { blocks: WidgetBlock[]; onAction?: (prompt: string) => void }) {
  return (
    <div className="space-y-3">
      {blocks.map((block, index) => (
        <div key={index} className="iw-enter">
          <WidgetBlockView block={block} onAction={onAction} />
        </div>
      ))}
    </div>
  );
}
